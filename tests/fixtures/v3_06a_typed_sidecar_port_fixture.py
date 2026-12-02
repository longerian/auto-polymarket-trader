"""V3-06A test-only fixture: the typed sidecar application-port Prefect
flow/task pair, the one explicitly injected typed test-owned application
port, and its fail-closed guards.

This module is the single importable deployment entrypoint the bounded
V3-06A Runner/ProcessWorker path may load inside a spawned flow-run
process. It is test-only per the frozen boundary ADR
``docs/architecture/2026-11-02-v3-06a-prefect-typed-sidecar-port-adr.md``:

- exactly one typed application-port invocation per flow-run process:
  each flow injects one typed port object into its sole task, the task
  calls exactly its one typed port method (``issue_next_prepare_intent``
  or ``persist_prepare_manifest``) exactly once, and any second
  invocation inside one flow-run process fails closed;
- the port adapter reconstructs only the exact isolated V3
  ``CandidateStore`` named in the test-owned request and invokes the
  existing application service
  (``SidecarNextIntentIssuanceService.issue_next_intent``) exactly once
  through the strict ``DailyReviewSidecarRepository`` port. It accepts
  no V2 store, discovers no default path, holds no credential, spawns
  no Agent or runtime backend, and reaches no
  trading/approval/risk/research/execution code;
- the additive V3-06B ``persist_prepare`` port mode adds exactly one
  second typed application-port path behind the same guards: the
  port's ``persist_prepare_manifest`` method reconstructs only the
  exact ``CandidateStore`` named in the same test-owned request
  format, reads the requested registered occurrence and its exact
  already existing sequence-1 PREPARE INTENT prefix, mints one
  synthetic ready-candidate capture bound to that exact durable
  scene, produces one genuine fact set through the exact real
  ``trader.application.sidecar_prepare_fact_producer`` operation and
  one genuine ``SidecarPrepareAssemblyResult`` through the exact real
  ``trader.application.sidecar_prepare_assembler`` operation inside
  the flow-run process, and invokes the existing
  ``SidecarPreparePersistenceService.persist_prepare`` exactly once
  through the strict ``DailyReviewSidecarRepository`` port (the
  exact ``trader.application.sidecar_prepare_persistence`` module).
  The path is reached only through its own dedicated additive flow
  and sole task (``v3_06b_persist_prepare_flow`` /
  ``typed_sidecar_prepare_persistence_task`` under the frozen
  distinct name ``daily-review-sidecar-prepare-persist``). The
  returned C1 record is discarded; the only return value is one
  fixed operational marker, and the path appends no checkpoint,
  completes no phase, publishes no child input, and spawns no work.
  The closed mode set carries exactly one further member — the
  invalid-result mode — whose single fake input ``None`` (the only
  non-genuine value anywhere in this fixture) reaches the same real
  service's ``persist_prepare`` exactly once and yields the existing
  fixed typed ``SidecarPrepareAssemblyRejection`` before any durable
  port call;
- the additive V3-06C ``verify_prepare_effect`` port mode adds exactly
  one READ-ONLY typed application-port path behind the same guards:
  the port's ``verify_prepare_effect`` method reconstructs only the
  exact ``CandidateStore`` named in the same test-owned request
  format, calls the real existing
  ``SidecarPrepareEffectVerifier.verify_prepare_effect`` (the frozen
  V3-04V3c3b read-only boundary, imported by its exact module path)
  exactly once over one ``VerifySidecarPrepareEffectRequest`` built
  from strict repository reads, through one narrow
  ``SidecarPrepareEffectProofSource`` whose occurrence and committed
  manifest reads come from the real isolated repository and whose only
  synthetic input is one immutable
  ``SidecarPrepareEffectEvidence`` bundle bound to the exact durable
  INTENT — the same single-sourced deterministic synthetic capture the
  06B persist path mints, so the verifier's genuine c3a/c2a replay
  reconstructs the committed manifest by construction. The synthetic
  evidence bytes are test fixture data only, never a production source
  or a new persistence authority. The path is reached only through its
  own dedicated additive flow and sole task
  (``v3_06c_verify_prepare_effect_flow`` /
  ``typed_sidecar_prepare_effect_proof_task`` under the frozen
  distinct name ``daily-review-sidecar-prepare-effect-proof``). The
  port appends nothing, executes no phase, and persists nothing: its
  only return value is the fixed five-field safe identifier tuple —
  the minted proof id and fingerprint plus the verified committed
  manifest id/fingerprint and bound intent checkpoint id. The closed
  mode set carries exactly one further member — the controlled
  missing-evidence mode — whose only difference is the evidence read
  returning the controlled missing bundle (``None``) for the exact
  bound intent through a subclass of the same narrow source (every
  occurrence/manifest read stays a real durable read), so the real
  unchanged verifier's own existing
  ``SidecarPrepareEffectProofRejection`` propagates unchanged and the
  flow/task terminate FAILED with no retry;
- the additive V3-06D ``complete_prepare`` port mode adds exactly one
  proof-gated typed application-port path behind the same guards: the
  port's ``complete_prepare`` method reconstructs only the exact
  ``CandidateStore`` named in the same test-owned request format,
  strictly reads the same durable occurrence, exact sequence-1
  PREPARE INTENT prefix, and one committed C1 manifest the 06C
  boundary reads, mints one genuine ``SidecarPrepareEffectProof``
  through the real existing
  ``SidecarPrepareEffectVerifier.verify_prepare_effect`` over the
  same narrow 06C ``SidecarPrepareEffectProofSource`` (never through
  the identifier-only 06C helper), and then hands that exact
  in-memory minted proof plus the caller's current ownership/time
  capability — one ``CompleteSidecarPrepareRequest`` built only from
  the request's attempt count and claim token plus one occurrence
  time (the request's parsed instant on the success row; the strictly
  derived durable ``lease_until`` on the lease-fence row) —
  straight to the existing
  ``SidecarPrepareCompletionService.complete_prepare`` through the
  same strict ``DailyReviewSidecarRepository`` port, both calls
  inside the one open store while the task is running and before the
  store closes: the minted proof, its private verifier capability,
  the ``CompleteSidecarPrepareRequest``, and the full c3c result
  object are never serialized, copied, reconstructed, or carried
  through any Prefect parameter, result, or state payload. The
  closed 06D mode pair shares that one unbranched path with exactly
  one derivation branch: the lease-fence row derives its occurrence
  time from the strictly read durable ``lease_until`` of the
  occurrence's parent job (failing closed when the parent holds no
  lease) instead of trusting the request's ``occurred_at``, so every
  classification, including the lease-fence row's unchanged
  real-repository ``ownership_or_time_fence_rejected`` zero-write
  outcome (equality at the lease boundary, no grace window), comes
  from the existing services alone. The path is reached only through
  its own dedicated additive flow and sole task
  (``v3_06d_complete_prepare_flow`` /
  ``typed_sidecar_prepare_completion_task`` under the frozen distinct
  name ``daily-review-sidecar-prepare-completion``). The only return
  value is one fixed three-field safe tuple — the c3c typed
  disposition value (the frozen closed classification vocabulary)
  plus the committed sequence-2 checkpoint id and semantic
  fingerprint for the committed disposition, fixed empty literals
  for every zero-write disposition — never a proof, request, token,
  path, evidence, or error text; that tuple is the one permitted
  bounded task/flow result, persisted by the dedicated 06D flow
  through the same explicit ``persist_result=True`` rationale as the
  06C flow and readable by the test-owned executor;
- the additive V3-06E ``issue_spawn_intent`` port mode adds exactly one
  typed application-port path behind the same guards that chains the
  real predecessor services and the real C4A issuance in one Prefect
  child process: the port's ``issue_spawn_intent`` method reconstructs
  only the exact ``CandidateStore`` named in the same test-owned
  request format, mints one genuine ``SidecarPrepareEffectProof``
  through the real existing
  ``SidecarPrepareEffectVerifier.verify_prepare_effect`` over the same
  narrow 06C read-only proof source (exactly as the 06D path does),
  then calls the existing
  ``SidecarPrepareCompletionService.complete_prepare`` exactly once —
  the genuine prerequisite sequence-2 PREPARE ``COMPLETED`` write —
  strictly re-reads the occurrence to observe the resulting legal
  sequence-2 checkpoint as the C4A precondition/baseline (failing
  closed unless the durable prefix carries exactly the complete
  committed completion semantics and the committed manifest is
  unchanged), and then passes that exact original in-memory
  completion object directly into the existing
  ``SidecarSpawnIntentIssuanceService.issue_spawn_intent`` through one
  ``IssueSidecarSpawnIntentRequest`` built only from the request's
  attempt count and claim token plus one occurrence time (the
  request's parsed instant on the success row; the strictly derived
  durable ``lease_until`` on the lease-fence row, while the preceding
  C3C call always keeps the request's valid leased instant). The
  minted proof, its private verifier capability, the completion
  request, the original C3C completion object and its one-object
  capability, the C4A request, and the full C4A result object are
  never serialized, copied, reconstructed, or carried through any
  Prefect parameter, result, or state payload. The path is reached
  only through its own dedicated additive flow and sole task
  (``v3_06e_issue_spawn_intent_flow`` /
  ``typed_sidecar_spawn_intent_task`` under the frozen distinct name
  ``daily-review-sidecar-spawn-intent``). The only return value is
  one fixed three-field safe tuple — the C4A typed disposition value
  plus the committed sequence-3 checkpoint id and semantic
  fingerprint for the committed disposition, fixed empty literals for
  every zero-write disposition — persisted by the dedicated 06E flow
  through the same explicit ``persist_result=True`` rationale as the
  06C/06D flows; the path spawns no work, creates no child
  ``DomainJob``, appends no sequence-4 or later row, and proves no
  spawn effect;
- the additive V3-06F ``request_spawn_attempt`` port mode adds exactly
  one typed application-port path behind the same guards that keeps
  the original genuine committed C4A result in memory and hands it
  straight to the existing C4B1 request boundary: the port's
  ``request_spawn_attempt`` method reconstructs only the exact
  ``CandidateStore`` named in the same test-owned request format and,
  inside the one open store while the task is running, runs the same
  genuine chain the 06E path runs — the real c3b verifier mints the
  genuine proof over the same narrow read-only source, the real c3c
  ``complete_prepare`` makes exactly one genuine sequence-2 write,
  the strict baseline re-read observes the legal sequence-2 prefix,
  and the exact original in-memory completion object goes to the real
  c4a ``issue_spawn_intent`` — then strictly re-reads the resulting
  prefix-3 chain (failing closed unless the durable prefix ends at
  exactly the committed sequence-3 row the C4A result returned and
  the committed manifest is unchanged) and passes that exact original
  C4A result object — never a copy, clone, reconstruction, or
  serialization — directly into the existing real
  ``SidecarSpawnAttemptRequestService.request_spawn_attempt`` through
  one ``RequestSidecarSpawnAttempt`` built only from the fixed
  one-based unit ordinal, the request's attempt count and claim
  token, and one requested time (the request's parsed instant on the
  success row; the strictly derived durable ``lease_until`` on the
  fence row, while both the C3C and C4A calls always keep the
  request's valid leased instant). The minted proof, its private
  verifier capability, the completion request, the original
  completion object and its one-object capability, the C4A request
  and result objects, the C4B1 request value, the minted persistence
  command, and the full record never cross any Prefect parameter,
  result, or state payload. The path is reached only through its own
  dedicated additive flow and sole task
  (``v3_06f_request_spawn_attempt_flow`` /
  ``typed_sidecar_spawn_attempt_task`` under the frozen distinct name
  ``daily-review-sidecar-spawn-attempt-request``). The only return
  value is one fixed four-field safe tuple — the fixed ``requested``
  classification plus the three minimum non-secret durable request
  identifiers (attempt id, semantic fingerprint, selected unit id) —
  persisted by the dedicated 06F flow through the same explicit
  ``persist_result=True`` rationale as the 06C/06D/06E flows. The
  fence row's unchanged real repository fence inside the unchanged
  real C4B1 service alone rejects at the existing equality boundary
  with zero C4B1 writes: the typed
  ``SidecarSpawnAttemptRejection`` propagates unchanged and the
  flow/task terminate FAILED with no retry; the path spawns no work,
  creates no child ``DomainJob``, appends no sequence-4 or later row,
  and makes no provider call;
- the additive V3-06G ``spawn_provider_outcome`` port mode adds
  exactly one typed application-port path behind the same guards that
  runs the same genuine prefix-3 → C4B1 ``REQUESTED`` chain the 06F
  success row runs and then hands the exact original C4B1 result's
  durable record straight to the existing real C4B2 executor inside
  the same one open store: the port's ``spawn_provider_outcome``
  method reconstructs only the exact ``CandidateStore`` named in the
  same test-owned request format, runs the genuine c3b verifier → c3c
  ``complete_prepare`` → c4a ``issue_spawn_intent`` → c4b1
  ``request_spawn_attempt`` chain exactly as the 06F success row
  does, strictly reads back the exact durable ``REQUESTED`` record as
  the prefix-3 baseline (failing closed unless the strict read equals
  the record the C4B1 call returned), and then executes the exact
  same frozen ``ExecuteSidecarSpawnAttempt`` value — built only from
  that exact durable record, the request's attempt count, the
  request's parsed leased instant as the one dispatch time, and the
  request's claim token — twice through the existing real
  ``SidecarSpawnProviderExecutor`` over the same real repository
  port, with one pure in-memory fixed-response stub provider whose
  binding is one fixed genuine ``SidecarSpawnProviderBinding`` value
  and whose one ``spawn`` return is one fixed synthetic ``ACCEPTED``
  ``SidecarSpawnProviderEvidence`` echoing the exact request it
  receives at the request's own dispatch time with one fixed
  synthetic external handle: the stub performs no network, process,
  credential, filesystem, or other external IO anywhere. The first
  execution — the fresh authorization — invokes the stub exactly once
  and the executor appends exactly one immutable ``ACCEPTED``
  outcome fact; the second execution — the exact replay of that
  identical frozen request object — returns the same durable outcome
  without invoking the stub and without adding any authorization or
  outcome, and the port fails closed unless the stub was invoked
  exactly once across both executions, the durable outcome is
  exactly the ``accepted`` state, both returned records are the
  exact same immutable outcome value, and that outcome binds exactly
  the same ``REQUESTED`` attempt and unit. The additive V3-06I
  terminal-proof step then proves the settled terminal effect
  read-only in the same one task process: the boundary strictly
  reads back the exact durable c4b2 authorization/outcome pair, and
  exactly one existing read-only
  ``SidecarSpawnEffectVerifier.verify_spawn_effect`` call over one
  ``VerifySidecarSpawnEffectRequest`` built from exactly that strict
  pair — through one narrow counting read source whose three reads
  are the repository's existing strict c4b2 authorization read,
  c4b2 outcome read, and bounded c4b3a history read, each performed
  exactly once — mints the one genuine ``SidecarSpawnEffectProof``
  from terminal original truth (the immutable accepted original
  outcome with exactly empty history); strict read-only snapshots of
  the unchanged prefix-3 checkpoint chain, the committed manifest,
  the parent DomainJob, the unchanged REQUESTED spawn-attempt/lease
  facts, the deterministic semantic continuation projection, and
  the provider authorization/outcome/history rows prove value
  equality across the proof call, the stub's invocation counter
  stays exactly one, and no write, append, or provider call exists
  anywhere in the step. The minted proof, its private verifier
  capability, the completion request, the original
  completion object, the C4A request and result objects, the C4B1
  request value, the exact C4B1 record, the
  ``ExecuteSidecarSpawnAttempt`` value, the executor's private
  command and grant capabilities, the stub provider, the typed
  evidence, the full outcome records, the verification request, and
  the minted terminal proof never cross any Prefect
  parameter, result, or state payload. The path is reached only
  through its own dedicated additive flow and sole task
  (``v3_06g_spawn_provider_outcome_flow`` /
  ``typed_sidecar_spawn_provider_outcome_task`` under the frozen
  distinct name ``daily-review-sidecar-spawn-provider-outcome``).
  The only return value is one fixed seven-field safe tuple — the
  durable outcome state classification, the fixed replay
  classification, the three minimum non-secret durable
  identifiers (attempt id, selected unit id, authorization id), and
  the fixed proof classification pair (the closed terminal
  proof-source value plus the closed accepted/rejected effect
  disposition) —
  persisted by the dedicated 06G flow through the same explicit
  ``persist_result=True`` rationale as the 06C/06D/06E/06F flows.
  The path spawns no work, creates no child ``DomainJob``, appends
  no sequence-4 or later row, and claims no external exactly-once
  effect: the honest cross-boundary contract is the durable pre-call
  authorization granting the one provider invocation, and every
  replay returning the same durable outcome with zero provider
  calls;
- the additive V3-06K ``spawn_completion`` port modes add exactly one
  typed application-port path each behind the same guards that reuses
  the genuine prefix-3 → C4B1 → C4B2 → C4B3B → C4C1 chain and then
  invokes the existing real C4C2
  ``SidecarSpawnCompletionService.complete_spawn`` once inside the
  same one open store: the ``spawn_completion`` row derives the
  second legal C4B1 request from the same exact in-memory committed
  C4A result (one-based ordinal 2), executes exactly one bounded C4B2
  authorization over one further pure in-memory fixed-response stub
  provider whose single ``spawn`` return echoes the request with the
  one fixed DISTINCT second synthetic ``ACCEPTED`` external handle,
  mints the second genuine V3-06I terminal proof, and verifies the
  complete two-unit all-accepted C4C1 inventory; the
  ``spawn_completion_rejected`` row reuses the exact V3-06J mixed
  accepted/rejected inventory chain unchanged (the fixed accepted
  handle on unit one, the fixed rejected no-handle response on unit
  two). Both rows then hand the exact ORIGINAL inventory value plus
  the caller's current ownership/time capability — the real parent
  job's attempt count, the request's valid leased instant, and the
  request's claim token — straight to the existing real C4C2 service
  through one narrow counting port whose eight successful-path reads
  (two occurrence reads plus attempt/outcome/history reads for each of
  two units) and one append all delegate to the real repository writer
  unchanged: the accepted
  row proves exactly one sequence-4 SPAWN ``COMPLETED`` append (the
  exact bounded port sequence of two occurrence reads, the per-unit
  attempt/outcome/history triples, and one append), one fresh strict
  readback observing the four-row prefix whose complete record equals
  the committed result's record, the current deterministic prefix-4
  projection, and the exact same-request prefix-4 replay the frozen
  C4C2 contract specifies returning the same committed record with
  zero appends and zero provider calls; the rejected row proves the
  closed ``rejected_units_blocked`` zero-write disposition with zero
  port IO, the unchanged prefix-3 chain, the unchanged parent
  job/attempt/lease facts, and the accepted unit's durable outcome
  and handle exactly as committed — the rejected path is never a
  success and never makes the descriptor effect-free. The minted
  proofs, the inventory, the completion request, the full C4C2 result
  object, and its one-object capability never cross any Prefect
  parameter, result, or state payload; both rows are reached through
  the existing dedicated 06G flow and sole task, and the only return
  value is one fixed four-field safe tuple — the C4C2 typed
  disposition value, the committed sequence-4 checkpoint id and
  semantic fingerprint (the two fixed absent literals for the
  zero-write blocker), and the gated inventory id;
- the additive V3-06L ``spawn_completion_projection`` port modes add
  exactly one typed application-port path each behind the same guards
  that reuses the complete V3-06K accepted/rejected chains unchanged
  and then passes the same in-process genuine current-parent-fenced
  sequence-4 COMMITTED result — or the typed zero-write blocked
  result of the exact V3-06J mixed inventory — straight to the
  unchanged real c4d1 pure projector
  ``project_sidecar_child_job_specs`` inside the same one task
  process: the accepted row proves exactly two strict ordered
  prospective specifications (one per canonical descriptor unit in
  one-based ordinal order, each binding the exact occurrence,
  descriptor, unit, terminal proof, justified accepted handle, and
  complete sequence-4 checkpoint, with two distinct independently
  content-addressed prospective job identities), then independently
  calls the projector on the actual same-request C4C2 replay result
  and proves the identical safe specification semantics; one separate
  in-memory counter counts the projector calls as evidence distinct
  from the C4C2 counting ports' own complete_spawn port-IO evidence,
  and no further spawn of any kind is performed to simulate the
  replay. Projecting adds no checkpoint, repository read or write,
  job, binding, schedule, lease/claim, or sequence-5 row: the
  counting ports, the stub counters, and fresh strict readbacks stay
  exactly at their post-C4C2 values. The rejected row proves the one
  fail-closed typed projection rejection — the fixed value-free
  not-genuine message its genuine committed-result handoff produces
  for every zero-write disposition — with no
  specifications and no new effects. The full proof, inventory,
  completion, handles, capabilities, projector inputs, and projector
  outputs never cross any Prefect parameter, result, or state
  payload; both rows are reached through the existing dedicated 06G
  flow and sole task, and the only return value is one fixed
  seven-field safe tuple — the four 06K fields plus the fixed
  projection classification and the two derived spec ids (the two
  fixed absent literals on the rejected row);
- the additive V3-06H ``spawn_provider_reconciliation`` port mode
  adds exactly one typed application-port path behind the same
  guards that runs the same genuine prefix-3 → C4B1 ``REQUESTED``
  chain the 06F success row runs and then settles one bounded
  one-unit reconciliation over the real existing C4B2 and C4B3A
  contracts inside the same one open store: the port's
  ``reconcile_spawn_provider_outcome`` method reconstructs only the
  exact ``CandidateStore`` named in the same test-owned request
  format, runs the genuine c3b verifier → c3c ``complete_prepare``
  → c4a ``issue_spawn_intent`` → c4b1 ``request_spawn_attempt``
  chain exactly as the 06G boundary does, strictly reads back the
  exact durable ``REQUESTED`` record as the prefix-3 baseline, and
  executes the same frozen ``ExecuteSidecarSpawnAttempt`` value —
  built only from that exact durable record, the request's attempt
  count, the request's parsed leased instant as the one dispatch
  time, and the request's claim token — exactly once through the
  existing real ``SidecarSpawnProviderExecutor`` over the same real
  repository port with one pure in-memory fixed-response stub
  provider whose one ``spawn`` return is one fixed synthetic
  ``UNKNOWN`` ``SidecarSpawnProviderEvidence`` echoing the exact
  request it receives at the request's own dispatch time with no
  external handle, so the executor alone appends exactly one
  immutable ``UNKNOWN`` outcome fact. The boundary then strictly
  reads back the exact durable c4b2 authorization/outcome pair
  through the repository's ``get_spawn_provider_attempt`` and
  ``get_spawn_provider_outcome`` reads, mints the one
  authority-bearing ``ReconcileSidecarSpawnOutcome`` only through
  the real c4b3a module-private mint over exactly that durable
  pair, and performs exactly one ``reconcile_one`` invocation of
  the existing real ``SidecarSpawnProviderReconciliationService``
  over the same open store's real repository port with one separate
  pure in-memory reconcile-only fixed-response stub port: the
  stub's immutable binding wraps the exact same c4b2 provider
  binding, and its one ``reconcile`` return is one fixed synthetic
  ``REJECTED`` ``SidecarSpawnProviderReconciliationEvidence``
  echoing the exact canonical request it receives at that request's
  own original outcome observation time with no external handle.
  The reconcile-only stub port exposes no ``spawn`` method — no
  second spawn attempt, retry, cancel, or any other provider
  mutation exists anywhere in the reconciliation path — and the
  port fails closed unless the reconciliation invoked the
  reconcile-only stub exactly once, never invoked the spawn stub a
  second time, the disposition is exactly the one appended
  classification, the durable observation is exactly the rejected
  state with no handle bound to the same authorization, and the
  strict re-reads prove the unchanged prefix-3 facts: the same
  checkpoint tuple observed before the provider execution (no
  sequence-4 or later row), the unchanged committed manifest, the
  unchanged durable ``REQUESTED`` record, the unchanged immutable
  ``UNKNOWN`` outcome, and exactly the one appended observation row
  as the whole bounded history. The additive V3-06I terminal-proof
  steps then bracket the one bounded reconciliation with two distinct
  read-only verifier invocations: before it, the
  ``SidecarSpawnEffectVerifier.verify_spawn_effect`` call over the
  same strictly read durable pair — through the same narrow counting
  read source performing exactly the three strict reads — fails
  closed with the one fixed typed
  ``SidecarSpawnEffectProofRejection`` of the unresolved terminal
  truth, proving the original ``UNKNOWN`` outcome with an empty
  bounded history mints nothing while value-equal strict read-only
  snapshots prove the failed attempt wrote nothing and the spawn
  stub counter stays exactly one; after it, a second verifier call
  over the same retained original ``UNKNOWN`` pair
  and the exact one-row bounded history mints the one genuine
  ``SidecarSpawnEffectProof`` from terminal reconciled truth,
  again between value-equal strict read-only snapshots and with
  both stub counters unchanged, so the proof itself proves the
  original outcome was retained ``UNKNOWN`` and closed by exactly
  the one terminal rejected observation. The minted proof, its
  private verifier capability, the completion request, the original
  completion object, the C4A request and result objects, the C4B1
  request value, the exact C4B1 record, the
  ``ExecuteSidecarSpawnAttempt`` value, the executor's private
  command and grant capabilities, both stub ports, the typed
  evidence values, the minted reconciliation request and its
  one-object one-use capability, the full records, the
  verification request, and the minted terminal proof never cross
  any Prefect parameter, result, or state payload. The path is
  reached only through its own dedicated additive flow and sole
  task (``v3_06h_spawn_provider_reconciliation_flow`` /
  ``typed_sidecar_spawn_provider_reconciliation_task`` under the
  frozen distinct name
  ``daily-review-sidecar-spawn-provider-reconciliation``). The only
  return value is one fixed seven-field safe tuple — the disposition
  classification, the durable observation state classification, the
  three minimum non-secret durable identifiers (attempt id,
  authorization id, observation id), and the fixed proof
  classification pair (the closed terminal proof-source value plus
  the closed accepted/rejected effect disposition) — persisted by
  the dedicated
  06H flow through the same explicit ``persist_result=True``
  rationale as the 06C/06D/06E/06F/06G flows. The path spawns no
  work, creates no child ``DomainJob``, appends no sequence-4 or
  later row, and proves no spawn effect: the rejected observation
  is reconciliation truth about the same already-authorized
  provider request, never evidence that a second spawn ran or that
  any child executed;
- the exact Codex-approved source loading (ADR section "Codex
  source-loading review"): namespace-package stubs are registered for
  all three forbidden package initializers — ``trader`` (whose
  initializer parses the repository-root dotenv credential file at
  import time), ``trader.application``, and ``trader.persistence``
  (both broad facades) — each stub's ``__path__`` pinned only to its
  repository source directory, before the first import of any of their
  submodules; a non-stub module already registered under any of the
  three names fails closed instead of silently proceeding. The real
  pure ``trader.jobs`` contract package keeps its own initializer; the
  application service is imported by its exact module path
  ``trader.application.sidecar_intent_issuance`` and the real
  ``CandidateStore`` from the exact module
  ``trader.persistence.store`` — never from either facade. No V2
  ``Storage``, no live ``data/`` path, and no credential file is ever
  imported or opened here: the one path this fixture opens is the
  temporary V3 database the test-owned request names, proven outside
  the repository checkout before the call;
- Prefect availability is proven before any application-port work: a
  test-controlled missing/unavailable runtime, or a caller outside a
  genuine Prefect task run context, raises the one fixed fail-closed
  blocker class with no message and performs no store reconstruction,
  no service call, and no fallback direct invocation;
- one fixed, non-sensitive controlled failure mode raises one fixed
  exception class with no message before any store or service touch;
- the frozen synthetic flow/task name ``daily-review-sidecar`` (the
  V3-05F/05G literals) is reused with the pinned task decorator's
  ``task_run_name`` parameter, so the persisted task-run name carries
  no generated suffix and reader assertions stay exact;
- the issuance task's only result is the V3 typed disposition value
  (e.g. ``appended`` / ``reconciliation_required``) — a V3 typed
  status value — and the persist-prepare port path's only result is
  one fixed operational marker. No claim token, ownership value,
  path, parameter repr, exception message, log, captured or source
  text, or semantic outcome is ever returned or rendered by this
  fixture; the issuance task executes no PREPARE and touches no
  manifest, the persist-prepare path persists exactly one assembled
  manifest through the unchanged C1 transaction, and nothing here
  appends a ``completed`` checkpoint, spawns an Agent, or infers any
  semantic outcome: Prefect COMPLETED/FAILED states stay operational
  observations only.
"""

from __future__ import annotations

import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import prefect

#: The frozen synthetic flow and sole-task name (the V3-05F/05G
#: ``daily-review-sidecar`` literal this boundary extends).
FIXTURE_FLOW_AND_TASK_NAME = "daily-review-sidecar"

#: The one importable flow entrypoint of this fixture module.
FIXTURE_ENTRYPOINT_ATTR = "v3_06a_typed_sidecar_flow"

#: The one importable V3-06B deployment entrypoint of this fixture
#: module: the dedicated persist-prepare flow below, loaded from the
#: same single fixture file.
FIXTURE_06B_ENTRYPOINT_ATTR = "v3_06b_persist_prepare_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06B
#: persist-prepare boundary — a distinct literal (never the V3-05F/05G
#: name), so the 06A reader assertions stay exact.
FIXTURE_06B_FLOW_AND_TASK_NAME = "daily-review-sidecar-prepare-persist"

#: The one importable V3-06C deployment entrypoint of this fixture
#: module: the dedicated read-only prepare-effect-proof flow below,
#: loaded from the same single fixture file.
FIXTURE_06C_ENTRYPOINT_ATTR = "v3_06c_verify_prepare_effect_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06C
#: prepare-effect-proof boundary — a distinct literal (never the
#: 05F/05G or 06B names), so the 06A/06B reader assertions stay exact.
FIXTURE_06C_FLOW_AND_TASK_NAME = "daily-review-sidecar-prepare-effect-proof"

#: The one importable V3-06D deployment entrypoint of this fixture
#: module: the dedicated proof-gated prepare-completion flow below,
#: loaded from the same single fixture file.
FIXTURE_06D_ENTRYPOINT_ATTR = "v3_06d_complete_prepare_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06D
#: prepare-completion boundary — a distinct literal (never the
#: 05F/05G, 06B, or 06C names), so the 06A/06B/06C reader assertions
#: stay exact.
FIXTURE_06D_FLOW_AND_TASK_NAME = (
    "daily-review-sidecar-prepare-completion"
)

#: The one importable V3-06E deployment entrypoint of this fixture
#: module: the dedicated proof-gated spawn-intent flow below, loaded
#: from the same single fixture file.
FIXTURE_06E_ENTRYPOINT_ATTR = "v3_06e_issue_spawn_intent_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06E
#: spawn-intent boundary — a distinct literal (never the 05F/05G, 06B,
#: 06C, or 06D names), so every earlier reader assertion stays exact.
FIXTURE_06E_FLOW_AND_TASK_NAME = "daily-review-sidecar-spawn-intent"

#: The one importable V3-06F deployment entrypoint of this fixture
#: module: the dedicated proof-gated spawn-attempt-request flow below,
#: loaded from the same single fixture file.
FIXTURE_06F_ENTRYPOINT_ATTR = "v3_06f_request_spawn_attempt_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06F
#: spawn-attempt-request boundary — a distinct literal (never any
#: earlier slice's name), so every earlier reader assertion stays
#: exact.
FIXTURE_06F_FLOW_AND_TASK_NAME = (
    "daily-review-sidecar-spawn-attempt-request"
)

#: The one importable V3-06G deployment entrypoint of this fixture
#: module: the dedicated proof-gated spawn-provider-outcome flow below,
#: loaded from the same single fixture file.
FIXTURE_06G_ENTRYPOINT_ATTR = "v3_06g_spawn_provider_outcome_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06G
#: spawn-provider-outcome boundary — a distinct literal (never any
#: earlier slice's name), so every earlier reader assertion stays
#: exact.
FIXTURE_06G_FLOW_AND_TASK_NAME = (
    "daily-review-sidecar-spawn-provider-outcome"
)

#: The one importable V3-06H deployment entrypoint of this fixture
#: module: the dedicated proof-gated spawn-provider-reconciliation
#: flow below, loaded from the same single fixture file.
FIXTURE_06H_ENTRYPOINT_ATTR = "v3_06h_spawn_provider_reconciliation_flow"

#: The frozen synthetic flow and sole-task name of the additive V3-06H
#: spawn-provider-reconciliation boundary — a distinct literal (never
#: any earlier slice's name), so every earlier reader assertion stays
#: exact.
FIXTURE_06H_FLOW_AND_TASK_NAME = (
    "daily-review-sidecar-spawn-provider-reconciliation"
)

#: The one environment name carrying the absolute path of the
#: test-owned typed request file (written by the test-owned executor
#: inside the scenario's temporary state root; its values — the
#: synthetic ownership token included — never reach any repr,
#: payload, or diagnostic surface).
REQUEST_ENVIRONMENT_NAME = "V3_06A_TYPED_PORT_REQUEST"

#: The exact frozen key set of the test-owned typed request file.
REQUEST_KEY_SET = frozenset(
    {
        "port_mode",
        "prefect_runtime",
        "v3_store_path",
        "occurrence_id",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
        "evidence_ref",
        "evidence_sha256",
    }
)

PORT_MODE_ISSUE = "issue"
PORT_MODE_CONTROLLED_FAILURE = "controlled_failure"
PORT_MODE_PERSIST_PREPARE = "persist_prepare"
PORT_MODE_PERSIST_PREPARE_INVALID_RESULT = (
    "persist_prepare_invalid_result"
)
PORT_MODE_VERIFY_PREPARE_EFFECT = "verify_prepare_effect"
PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE = (
    "verify_prepare_effect_missing_evidence"
)
PORT_MODE_COMPLETE_PREPARE = "complete_prepare"
PORT_MODE_COMPLETE_PREPARE_LEASE_FENCE = (
    "complete_prepare_lease_fence"
)
PORT_MODE_ISSUE_SPAWN_INTENT = "issue_spawn_intent"
PORT_MODE_ISSUE_SPAWN_INTENT_LEASE_FENCE = (
    "issue_spawn_intent_lease_fence"
)
PORT_MODE_REQUEST_SPAWN_ATTEMPT = "request_spawn_attempt"
PORT_MODE_REQUEST_SPAWN_ATTEMPT_LEASE_FENCE = (
    "request_spawn_attempt_lease_fence"
)
PORT_MODE_SPAWN_PROVIDER_OUTCOME = "spawn_provider_outcome"
PORT_MODE_SPAWN_TERMINAL_INVENTORY = "spawn_terminal_inventory"
PORT_MODE_SPAWN_PROVIDER_RECONCILIATION = (
    "spawn_provider_reconciliation"
)
PORT_MODE_SPAWN_COMPLETION = "spawn_completion"
PORT_MODE_SPAWN_COMPLETION_REJECTED = "spawn_completion_rejected"
PORT_MODE_SPAWN_COMPLETION_PROJECTION = (
    "spawn_completion_projection"
)
PORT_MODE_SPAWN_COMPLETION_PROJECTION_REJECTED = (
    "spawn_completion_projection_rejected"
)
PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY = "spawn_completion_envelope_policy"
PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED = (
    "spawn_completion_envelope_policy_rejected"
)
PORT_MODE_SPAWN_COMPLETION_INPUT_PUBLICATION = (
    "spawn_completion_input_publication"
)
PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION = (
    "spawn_completion_child_registration"
)
PREFECT_RUNTIME_AVAILABLE = "available"
PREFECT_RUNTIME_UNAVAILABLE = "unavailable"

#: The replay-only stage-trace switch: the replay harness sets it to
#: exactly ``"1"`` to arm the fixed-event trace below; every other
#: environment leaves the trace inert.
_REPLAY_STAGE_TRACE_ENVIRONMENT_NAME = "V3_06A_REPLAY_STAGE_TRACE"

#: The fixed trace filename (a bare literal, never composed from any
#: runtime value) resolved beneath the run's ``PREFECT_HOME``.
_REPLAY_STAGE_TRACE_FILENAME = "v3_06a_replay_stage_trace.log"

_REPLAY_STAGE_MARKER_MODULE_IMPORT = "module_import"
_REPLAY_STAGE_MARKER_FLOW_ENTRY = "flow_entry"
_REPLAY_STAGE_MARKER_TASK_ENTRY = "task_entry"
_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY = "port_method_entry"
_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN = "service_call_return"
_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE = "store_close_complete"
_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN = "port_success_return"
_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN = "task_function_return"
_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN = "flow_function_return"

#: The complete marker allowlist: the trace writer refuses every
#: marker outside this frozen set, so only these nine fixed
#: fixture-stage names can ever reach the trace file through this
#: writer (the replay process-bootstrap probe independently appends
#: its own two fixed engine import-boundary markers to the same trace
#: file). The four fixed successful-boundary
#: markers (``service_call_return``, ``store_close_complete``,
#: ``task_function_return``, ``flow_function_return``) are written
#: only after the preceding fixed boundary statement returned without
#: raising, so each one pins exactly one deterministic success point
#: of the replay-only stage trace.
_REPLAY_STAGE_MARKER_ALLOWLIST = frozenset(
    {
        _REPLAY_STAGE_MARKER_MODULE_IMPORT,
        _REPLAY_STAGE_MARKER_FLOW_ENTRY,
        _REPLAY_STAGE_MARKER_TASK_ENTRY,
        _REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY,
        _REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN,
        _REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE,
        _REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN,
        _REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN,
        _REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN,
    }
)


def _record_replay_stage_marker(marker: str) -> None:
    """Append one fixed allowlisted stage marker (best-effort).

    Armed only when the replay harness sets
    ``V3_06A_REPLAY_STAGE_TRACE`` to exactly ``"1"`` and a
    ``PREFECT_HOME`` is present, the payload is the fixed marker name
    alone — never request values, environment values, exception text,
    paths, Prefect dynamic explanation suffixes, or any other variable
    data — appended as a single ``O_APPEND`` write to the fixed
    filename beneath ``PREFECT_HOME``, created with owner-only
    permissions.  Every failure mode (unset or empty ``PREFECT_HOME``,
    an unwritable target, ...) is swallowed silently so flow, task,
    and port behavior is identical whether or not the trace is
    available.
    """
    try:
        if os.environ.get(_REPLAY_STAGE_TRACE_ENVIRONMENT_NAME) != "1":
            return
        if marker not in _REPLAY_STAGE_MARKER_ALLOWLIST:
            return
        prefect_home = os.environ.get("PREFECT_HOME")
        if not prefect_home:
            # Never fall back to a default home outside the run-owned
            # state root.
            return
        target = Path(prefect_home) / _REPLAY_STAGE_TRACE_FILENAME
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
        descriptor = os.open(target, flags, 0o600)
        try:
            os.write(descriptor, (marker + "\n").encode("ascii"))
        finally:
            os.close(descriptor)
    except Exception:
        # Best-effort diagnostic only: unavailability changes nothing.
        return

#: The exact ``trader`` module paths this fixture may ever import: the
#: real pure ``trader.jobs`` contract package (its own package
#: initializer runs for real — it contains only pure job/sidecar
#: contract re-exports), the exact real application service module, the
#: exact real V3 store module, — for the additive V3-06B
#: persist-prepare mode — the exact real PREPARE fact-producer,
#: assembler, and persistence-service modules, — for the additive
#: V3-06C read-only verify mode — the exact real c3b prepare
#: effect-proof module (whose own frozen import closure stays inside
#: the producer/assembler/jobs set), — for the additive V3-06D
#: proof-gated completion mode — the exact real c3c prepare-completion
#: module (whose own frozen import closure stays inside the
#: proof/jobs/persistence-errors set), — for the additive V3-06E
#: spawn-intent mode — the exact real c4a spawn-intent module (whose
#: own frozen import closure stays inside the completion/proof/jobs/
#: persistence-errors set), and — for the additive V3-06F
#: spawn-attempt-request mode — the exact real c4b1
#: spawn-attempt-request application module (whose own frozen import
#: closure stays inside the spawn-intent/jobs/persistence set), and —
#: for the additive V3-06G spawn-provider-outcome mode — the exact
#: real c4b2 spawn-provider-outcome application module (the one-unit
#: executor; whose own frozen import closure stays inside the c4b1/
#: c4b2-persistence/jobs set) plus the exact real c4b2
#: spawn-provider-outcome persistence value-contract module its fixed
#: synthetic binding is built through, and — for the additive V3-06H
#: spawn-provider-reconciliation mode — the exact real c4b3a
#: spawn-provider-reconciliation application module (the bounded
#: one-unit service and its module-private request mint; whose own
#: frozen import closure stays inside the c4b1/c4b2-persistence/
#: c4b3a-persistence/persistence-errors set) plus the exact real
#: c4b3a spawn-provider-reconciliation persistence value-contract
#: module the reconcile-only stub's fixed synthetic reconciliation
#: binding is built through, and — for the additive V3-06I
#: terminal-proof step of both the 06G and 06H boundaries — the
#: exact real c4b3b spawn-effect-proof application module (the one
#: read-only terminal verifier; whose own frozen import closure
#: stays inside the c4b2-persistence/c4b3a-persistence set already
#: allowed above), and — for the additive V3-06N publication mode —
#: the exact real d3b whole-batch source-payload encoder module, the
#: exact real d4b1 child-input content deriver/resolver module, the
#: exact real d4b2b1 private content-root initializer/verifier
#: module, the exact real d4b2b2b publication entry module, and the
#: exact real read-only child-input content persistence seam module
#: whose typed rejection class the resolver's absent-leaf proof
#: catches (each of whose own frozen import closures stay inside the
#: binding-evidence/c4d1/c4c2 set already allowed above or the
#: standard library). The
#: three package initializers
#: ``trader``/``trader.application``/``trader.persistence`` are replaced
#: by namespace stubs (see ``_install_v3_06a_namespace_stubs``), every
#: facade re-export import stays unreachable, and every V2 module and
#: trading/approval/risk/research/execution path stays unreachable.
ALLOWED_TRADER_IMPORT_MODULES = (
    "trader.jobs",
    "trader.application.sidecar_intent_issuance",
    "trader.persistence.store",
    "trader.application.sidecar_prepare_fact_producer",
    "trader.application.sidecar_prepare_assembler",
    "trader.application.sidecar_prepare_persistence",
    "trader.application.sidecar_prepare_effect_proof",
    "trader.application.sidecar_prepare_completion",
    "trader.application.sidecar_spawn_intent",
    "trader.application.sidecar_spawn_attempt_request",
    "trader.application.sidecar_spawn_provider_outcome",
    "trader.persistence.sidecar_spawn_provider_outcome",
    "trader.application.sidecar_spawn_provider_reconciliation",
    "trader.persistence.sidecar_spawn_provider_reconciliation",
    "trader.application.sidecar_spawn_effect_proof",
    "trader.application.sidecar_child_binding_evidence",
    "trader.application.sidecar_child_input_content",
    "trader.application.sidecar_child_input_content_root",
    "trader.application.sidecar_child_input_publication",
    "trader.persistence.sidecar_child_input_content_read",
)

#: The three package initializers whose execution this boundary forbids
#: in a flow-run process, each replaced by a namespace-package stub
#: whose ``__path__`` is pinned only to that package's repository
#: source directory (the Codex source-loading review of the frozen ADR:
#: the root initializer parses the repository dotenv credential file,
#: and the application/persistence facades import substantially broader
#: surfaces than this selected boundary).
NAMESPACE_STUB_PACKAGES = (
    ("trader", ("trader",)),
    ("trader.application", ("trader", "application")),
    ("trader.persistence", ("trader", "persistence")),
)

#: The marker attribute carried only by this fixture's namespace stubs:
#: a module already registered under a stubbed name without the marker
#: is a real imported package, and proceeding would silently execute or
#: reuse exactly the forbidden initializer surface — so it fails closed.
NAMESPACE_STUB_SENTINEL = "__v3_06a_namespace_stub__"

_LOWERCASE_HEX = frozenset("0123456789abcdef")


class V3_06AFixedApplicationPortFailure(Exception):
    """The one fixed, non-sensitive controlled application-port failure.

    Deliberately carries no message and no data: the observable surface
    of the controlled failure is only the terminal FAILED state types —
    never an exception message, parameters, results, state payloads,
    logs, or task inputs.
    """


class V3_06APrefectRuntimeUnavailable(Exception):
    """The one fixed fail-closed Prefect-runtime-unavailable blocker.

    Deliberately carries no message and no data. Raised before any
    store reconstruction or application-service call when the runtime
    is test-controlled missing/unavailable or the caller is not inside
    a genuine Prefect task run context; there is no fallback direct
    invocation anywhere in this fixture.
    """


class V3_06AForbiddenParentPackagePresent(Exception):
    """The one fixed fail-closed forbidden-parent-package blocker.

    Deliberately carries no message and no data. Raised when a
    non-stub version of any of the three stubbed package initializers
    (``trader``, ``trader.application``, ``trader.persistence``) is
    already registered in ``sys.modules``: proceeding would silently
    reuse the forbidden initializer surface, so the application port
    stops instead.
    """


def _install_v3_06a_namespace_stubs() -> None:
    """Install the three exact namespace-package stubs, fail-closed.

    For each of ``trader``, ``trader.application``, and
    ``trader.persistence``: register a namespace module under
    ``sys.modules`` whose ``__path__`` is pinned only to that package's
    repository source directory, so importing the exact real submodules
    (``trader.jobs``, ``trader.application.sidecar_intent_issuance``,
    ``trader.persistence.store`` and the store's transitive modules)
    loads exactly those real sources while the three package
    initializers never execute. An already-registered module under a
    stubbed name is accepted only when it carries this fixture's stub
    sentinel; any non-stub (real imported) package fails closed through
    :class:`V3_06AForbiddenParentPackagePresent` rather than silently
    proceeding. Must run before the first import of any submodule of
    the three stubbed packages.
    """

    repository_root = Path(__file__).resolve().parents[2]
    for module_name, relative in NAMESPACE_STUB_PACKAGES:
        existing = sys.modules.get(module_name)
        if existing is not None:
            if not getattr(existing, NAMESPACE_STUB_SENTINEL, False):
                raise V3_06AForbiddenParentPackagePresent
            continue
        stub = types.ModuleType(module_name)
        stub.__path__ = [str(repository_root.joinpath(*relative))]
        setattr(stub, NAMESPACE_STUB_SENTINEL, True)
        sys.modules[module_name] = stub


def _require_store_path_outside_checkout(request: dict) -> None:
    """Prove the requested isolated V3 store path is outside the
    repository checkout before any store reconstruction.

    The Codex source-loading review of the frozen ADR:
    ``CandidateStore.open`` requires an explicit caller-supplied path,
    writes only that file, and its live-V2 guard compares the supplied
    resolved path against a lexically constructed canonical path
    without opening or statting it — so the one path this fixture may
    ever open is the temporary V3 file the test-owned request names,
    and that path is proven (resolved, symlink-following) to lie
    outside the repository checkout before the call. Fixed rejection
    text only; the path itself is never rendered.
    """

    resolved = os.path.realpath(os.fsdecode(request["v3_store_path"]))
    checkout = os.path.realpath(
        os.fspath(Path(__file__).resolve().parents[2])
    )
    if resolved == checkout or resolved.startswith(checkout + os.sep):
        raise ValueError(
            "the V3-06A typed-port request names a store path inside "
            "the repository checkout; the application port fails closed"
        ) from None


def _require_text(name: str, value: object) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(
            "the V3-06A typed-port request field "
            + name
            + " must be non-empty text; the application port fails closed"
        ) from None
    return value


def _parse_request_utc(value: object) -> datetime:
    if type(value) is not str:
        raise ValueError(
            "the V3-06A typed-port request occurred_at must be ISO-8601 "
            "text; the application port fails closed"
        ) from None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(
            "the V3-06A typed-port request occurred_at must be ISO-8601 "
            "text; the application port fails closed"
        ) from None
    if type(parsed.tzinfo) is not timezone:
        raise ValueError(
            "the V3-06A typed-port request occurred_at must be UTC-aware; "
            "the application port fails closed"
        ) from None
    if parsed.utcoffset() != timedelta(0):
        raise ValueError(
            "the V3-06A typed-port request occurred_at must be UTC-aware; "
            "the application port fails closed"
        ) from None
    return parsed


def _load_request() -> dict:
    """Load and strictly validate the test-owned typed request.

    Every rejection is fixed text that never echoes a request value —
    the synthetic ownership token included — and no request content is
    ever rendered, logged, or returned beyond this process boundary.
    """

    path_text = os.environ.get(REQUEST_ENVIRONMENT_NAME)
    if type(path_text) is not str or not path_text.strip():
        raise ValueError(
            "the V3-06A typed-port request path is missing; the "
            "application port fails closed"
        ) from None
    try:
        raw = json.loads(Path(path_text).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(
            "the V3-06A typed-port request file is unreadable; the "
            "application port fails closed"
        ) from None
    if not isinstance(raw, dict) or set(raw) != REQUEST_KEY_SET:
        raise ValueError(
            "the V3-06A typed-port request carries an unexpected field "
            "set; the application port fails closed"
        ) from None
    if raw["port_mode"] not in (
        PORT_MODE_ISSUE,
        PORT_MODE_CONTROLLED_FAILURE,
        PORT_MODE_PERSIST_PREPARE,
        PORT_MODE_PERSIST_PREPARE_INVALID_RESULT,
        PORT_MODE_VERIFY_PREPARE_EFFECT,
        PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE,
        PORT_MODE_COMPLETE_PREPARE,
        PORT_MODE_COMPLETE_PREPARE_LEASE_FENCE,
        PORT_MODE_ISSUE_SPAWN_INTENT,
        PORT_MODE_ISSUE_SPAWN_INTENT_LEASE_FENCE,
        PORT_MODE_REQUEST_SPAWN_ATTEMPT,
        PORT_MODE_REQUEST_SPAWN_ATTEMPT_LEASE_FENCE,
        PORT_MODE_SPAWN_PROVIDER_OUTCOME,
        PORT_MODE_SPAWN_TERMINAL_INVENTORY,
        PORT_MODE_SPAWN_PROVIDER_RECONCILIATION,
        PORT_MODE_SPAWN_COMPLETION,
        PORT_MODE_SPAWN_COMPLETION_REJECTED,
        PORT_MODE_SPAWN_COMPLETION_PROJECTION,
        PORT_MODE_SPAWN_COMPLETION_PROJECTION_REJECTED,
        PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY,
        PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED,
        PORT_MODE_SPAWN_COMPLETION_INPUT_PUBLICATION,
        PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION,
    ):
        raise ValueError(
            "the V3-06A typed-port request port_mode is outside the "
            "closed mode set; the application port fails closed"
        ) from None
    if raw["prefect_runtime"] not in (
        PREFECT_RUNTIME_AVAILABLE,
        PREFECT_RUNTIME_UNAVAILABLE,
    ):
        raise ValueError(
            "the V3-06A typed-port request prefect_runtime is outside the "
            "closed runtime set; the application port fails closed"
        ) from None
    if type(raw["expected_attempt_count"]) is not int or (
        raw["expected_attempt_count"] < 1
    ):
        raise ValueError(
            "the V3-06A typed-port request expected_attempt_count must be "
            "a positive integer; the application port fails closed"
        ) from None
    _require_text("v3_store_path", raw["v3_store_path"])
    _require_text("occurrence_id", raw["occurrence_id"])
    _require_text("claim_token", raw["claim_token"])
    _require_text("evidence_ref", raw["evidence_ref"])
    evidence_sha256 = _require_text("evidence_sha256", raw["evidence_sha256"])
    if len(evidence_sha256) != 64 or not set(evidence_sha256) <= _LOWERCASE_HEX:
        raise ValueError(
            "the V3-06A typed-port request evidence_sha256 must be a "
            "lowercase SHA-256 digest; the application port fails closed"
        ) from None
    _parse_request_utc(raw["occurred_at"])
    return raw


def _require_prefect_runtime_available(request: dict) -> None:
    """Prove a genuine Prefect runtime before any application-port work.

    Fail-closed shapes that raise the one fixed blocker class and stop
    before any store reconstruction or service call: the
    test-controlled missing/unavailable runtime marker, a caller
    outside a genuine Prefect task run context (this fixture's one
    real runtime probe), and a context probe that itself raises — the
    pinned runtime raises its own missing-context error when no run
    context is installed, and that Prefect exception/message is
    converted to the fixed blocker instead of propagating. There is no
    fallback direct invocation.
    """

    if request["prefect_runtime"] == PREFECT_RUNTIME_UNAVAILABLE:
        raise V3_06APrefectRuntimeUnavailable
    try:
        from prefect.context import TaskRunContext, get_run_context
    except ImportError:
        raise V3_06APrefectRuntimeUnavailable from None
    try:
        run_context = get_run_context()
    except Exception:
        # No Prefect run context is installed: the probe's own error
        # (the pinned runtime's missing-context exception, whatever its
        # exact name) is never propagated — the one fixed blocker
        # replaces it, with exception chaining suppressed so no Prefect
        # message can reach any later rendering.
        raise V3_06APrefectRuntimeUnavailable from None
    if not isinstance(run_context, TaskRunContext):
        raise V3_06APrefectRuntimeUnavailable


def _invoke_application_service_once(request: dict) -> str:
    """The one typed application boundary of this fixture.

    Installs the three exact namespace-package stubs, proves the
    requested isolated V3 store path lies outside the repository
    checkout, reconstructs only the exact ``CandidateStore`` named in
    the test-owned request through the exact real
    ``trader.persistence.store`` module (never a V2 store, never a
    default path, never a facade import), and invokes the existing
    application service — imported by its exact module path
    ``trader.application.sidecar_intent_issuance`` — exactly once
    through the strict ``DailyReviewSidecarRepository`` port. The store
    handle is closed on every path; the only returned value is the V3
    typed disposition value.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_intent_issuance import (
        IssueSidecarNextIntentRequest,
        SidecarNextIntentIssuanceService,
    )
    from trader.jobs import SidecarEvidenceRef
    from trader.persistence.store import CandidateStore

    store = CandidateStore.open(request["v3_store_path"])
    try:
        service = SidecarNextIntentIssuanceService(
            store.sidecar_repository()
        )
        result = service.issue_next_intent(
            IssueSidecarNextIntentRequest(
                occurrence_id=request["occurrence_id"],
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=_parse_request_utc(request["occurred_at"]),
                claim_token=request["claim_token"],
                evidence=(
                    SidecarEvidenceRef(
                        ref=request["evidence_ref"],
                        sha256=request["evidence_sha256"],
                    ),
                ),
            )
        )
        # Fixed successful boundary: the one application service call
        # returned without raising, before the finally cleanup below
        # runs (the marker is written only here, never on its raise
        # paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    return result.disposition.value


#: The fixed synthetic source identity of the one persist-prepare
#: capture (a bare literal, never composed from request or store
#: values).
_PERSIST_PREPARE_SOURCE_ID = "source-0"

#: The fixed synthetic candidate identity of the one persist-prepare
#: capture (a bare literal, never composed from request or store
#: values).
_PERSIST_PREPARE_CANDIDATE_ID = "cand-0"

#: The fixed synthetic code revision of the one persist-prepare
#: assembly request (a bare literal, never a request or store value).
_PERSIST_PREPARE_CODE_REVISION = "e" * 40

#: The one fixed operational marker the persist-prepare port path
#: returns: a bare literal carrying no record, token, path, captured
#: or source text, disposition, or semantic claim.
PERSIST_PREPARE_OPERATIONAL_MARKER = "persist_prepare_invoked_once"


def _mint_synthetic_prepare_capture(occurrence, intent, capture_schema) -> bytes:
    """Mint the one deterministic synthetic PREPARE capture (06B/06C).

    The single source of the synthetic capture bytes both durable
    paths share: the fixed synthetic identities, the fixed research
    payload, and the cutoff/publish instants derived at fixed offsets
    from the durable intent time and the durable parent deadline —
    canonically JSON-encoded over the loaded occurrence and its exact
    sequence-1 PREPARE INTENT. The 06B persist path mints this capture
    when it commits the one manifest, and the 06C evidence bundle
    mints the identical bytes when the real verifier replays the
    producer and assembler over it, so the replay reconstructs the
    committed manifest by construction. The bytes are synthetic test
    fixture data bound to the exact durable scene — never a production
    source, never persisted outside the genuine application services.
    """

    intent_at = intent.occurred_at
    return json.dumps(
        {
            "$schema": capture_schema,
            "source_id": _PERSIST_PREPARE_SOURCE_ID,
            "occurrence_id": occurrence.occurrence_id,
            "parent_job_fingerprint": (
                occurrence.parent_job_fingerprint
            ),
            "intent_checkpoint_id": intent.checkpoint_id,
            "intent_fingerprint": intent.semantic_fingerprint,
            "candidate": {
                "ordinal": 0,
                "candidate_id": _PERSIST_PREPARE_CANDIDATE_ID,
                "terminally_suppressed": False,
                "decision_cutoff": (
                    intent_at + timedelta(hours=2)
                ).isoformat(),
                "deadline": (
                    occurrence.parent_job.deadline_at
                ).isoformat(),
                "research": {
                    "ranking": "home",
                    "confidence": "medium",
                    "evidence": [
                        {
                            "claim": "fixture claim",
                            "source_url": "https://example.test/report",
                            "source_name": "Fixture Wire",
                            "published_at": (
                                intent_at + timedelta(hours=1)
                            ).isoformat(),
                            "supports": "home",
                        }
                    ],
                },
            },
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _persist_prepare_once(request: dict) -> str:
    """The one typed PREPARE-persistence application boundary (06B).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Reads the requested registered
    occurrence and its exact already existing sequence-1 PREPARE
    INTENT prefix, mints one synthetic ready-candidate capture bound
    to that exact durable scene (the fixed synthetic identities plus
    cutoff/deadline/publish instants derived at fixed offsets from
    the durable intent time), produces one genuine fact set through
    the real ``trader.application.sidecar_prepare_fact_producer``
    operation and one genuine ``SidecarPrepareAssemblyResult`` through
    the real ``trader.application.sidecar_prepare_assembler``
    operation in this flow-run process, and invokes the existing
    ``SidecarPreparePersistenceService.persist_prepare`` exactly once
    through the strict ``DailyReviewSidecarRepository`` port imported
    from the exact ``trader.application.sidecar_prepare_persistence``
    module. The returned C1 record is discarded — the only return
    value is the one fixed operational marker — and the store handle
    is closed on every path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from hashlib import sha256

    from trader.application.sidecar_prepare_assembler import (
        DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
        AssembleSidecarPrepareManifestRequest,
        assemble_sidecar_prepare_manifest,
    )
    from trader.application.sidecar_prepare_fact_producer import (
        DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
        DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
        PrepareCapturedSource,
        PrepareSourceInventoryEntry,
        ProduceDailyReviewPrepareFactsRequest,
        produce_daily_review_prepare_facts,
    )
    from trader.application.sidecar_prepare_persistence import (
        SidecarPreparePersistenceService,
    )
    from trader.persistence.store import CandidateStore

    occurred_at = _parse_request_utc(request["occurred_at"])
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06B typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        intent = occurrence.checkpoints[0]
        capture = _mint_synthetic_prepare_capture(
            occurrence,
            intent,
            DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
        )
        facts = produce_daily_review_prepare_facts(
            ProduceDailyReviewPrepareFactsRequest(
                producer_contract_version=(
                    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                source_inventory=(
                    PrepareSourceInventoryEntry(
                        source_id=_PERSIST_PREPARE_SOURCE_ID,
                        captured_sha256=sha256(capture).hexdigest(),
                    ),
                ),
                captures=(
                    PrepareCapturedSource(
                        source_id=_PERSIST_PREPARE_SOURCE_ID,
                        content_bytes=capture,
                    ),
                ),
            )
        ).fact_set
        result = assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=(
                    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                facts=facts,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
                code_revision=_PERSIST_PREPARE_CODE_REVISION,
            )
        )
        service = SidecarPreparePersistenceService(repository)
        service.persist_prepare(result)
        # Fixed successful boundary: the one application service call
        # returned without raising, before the finally cleanup below
        # runs (the marker is written only here, never on its raise
        # paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    return PERSIST_PREPARE_OPERATIONAL_MARKER


def _persist_prepare_invalid_result_once(request: dict) -> None:
    """The one confined fake-input rejection path of the 06B boundary.

    The exact same fail-closed setup (namespace stubs, outside-checkout
    proof, exact-module imports) reconstructs the named isolated store
    and its strict repository, constructs the real
    ``SidecarPreparePersistenceService``, and calls its existing
    ``persist_prepare`` exactly once with the one deliberate fake
    input ``None`` — the only non-genuine value anywhere in this
    fixture. The service's own genuine-result validation raises the
    existing fixed typed ``SidecarPrepareAssemblyRejection`` before
    any durable port call, so nothing is read or written through the
    repository; the store handle is closed on every path and no value
    is returned (a return would itself be a contract breach the
    caller fails closed on).
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_persistence import (
        SidecarPreparePersistenceService,
    )
    from trader.persistence.store import CandidateStore

    store = CandidateStore.open(request["v3_store_path"])
    try:
        SidecarPreparePersistenceService(
            store.sidecar_repository()
        ).persist_prepare(None)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)


class _V3_06CIsolatedPrepareEffectProofSource:
    """The one narrow read-only proof source of the 06C boundary.

    Implements the frozen ``SidecarPrepareEffectProofSource`` protocol
    over exactly the real strict ``DailyReviewSidecarRepository`` port
    of the one isolated store the test-owned request names: the
    occurrence read and the committed C1 manifest read are REAL
    durable reads (the manifest read returns the exact tuple — never a
    collapsed record or ``None`` — so multiplicity stays visible to
    the verifier), and the only synthetic input is the one immutable
    ``SidecarPrepareEffectEvidence`` bundle, minted from the same
    single-sourced deterministic synthetic capture as the 06B persist
    path and returned ONLY for the exact durable sequence-1 PREPARE
    INTENT checkpoint id of the bound occurrence — any other id, an
    absent occurrence, or an advanced prefix is absence. It writes
    nothing and persists nothing: it is test fixture wiring around
    real durable reads, never a production source and never a new
    persistence authority.
    """

    __slots__ = ("_repository", "_occurrence_id")

    def __init__(self, repository, occurrence_id: str) -> None:
        self._repository = repository
        self._occurrence_id = occurrence_id

    def get_occurrence(self, occurrence_id: str):
        return self._repository.get(occurrence_id)

    def get_prepare_manifests(self, occurrence_id: str) -> tuple:
        record = self._repository.get_prepare_manifest(occurrence_id)
        return () if record is None else (record,)

    def get_prepare_effect_evidence(self, intent_checkpoint_id: str):
        from hashlib import sha256

        from trader.application.sidecar_prepare_effect_proof import (
            SidecarPrepareEffectEvidence,
        )
        from trader.application.sidecar_prepare_fact_producer import (
            DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
            PrepareCapturedSource,
            PrepareSourceInventoryEntry,
        )

        occurrence = self._repository.get(self._occurrence_id)
        if occurrence is None:
            return None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            return None
        intent = checkpoints[0]
        if intent.checkpoint_id != intent_checkpoint_id:
            return None
        capture = _mint_synthetic_prepare_capture(
            occurrence,
            intent,
            DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
        )
        return SidecarPrepareEffectEvidence(
            source_inventory=(
                PrepareSourceInventoryEntry(
                    source_id=_PERSIST_PREPARE_SOURCE_ID,
                    captured_sha256=sha256(capture).hexdigest(),
                ),
            ),
            captures=(
                PrepareCapturedSource(
                    source_id=_PERSIST_PREPARE_SOURCE_ID,
                    content_bytes=capture,
                ),
            ),
            code_revision=_PERSIST_PREPARE_CODE_REVISION,
        )


class _V3_06CMissingEvidenceProofSource(
    _V3_06CIsolatedPrepareEffectProofSource
):
    """The one controlled missing-evidence proof source (06C rejection).

    The exact same narrow read-only source — the occurrence read and
    the committed C1 manifest-tuple read stay REAL durable reads
    through the real strict repository, inherited unchanged — with
    exactly one controlled test seam: the evidence read performs the
    same durable occurrence/prefix reads and returns the controlled
    missing bundle (``None``) for the exact bound durable sequence-1
    PREPARE INTENT checkpoint id, so the real unchanged verifier fails
    closed on its existing ``SidecarPrepareEffectProofRejection``
    absent-evidence path. Any other checkpoint id is ordinary absence
    exactly as in the genuine source. It mints no capture, constructs
    no evidence bundle, writes nothing, and persists nothing.
    """

    def get_prepare_effect_evidence(self, intent_checkpoint_id: str):
        occurrence = self._repository.get(self._occurrence_id)
        if occurrence is None:
            return None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            return None
        if checkpoints[0].checkpoint_id == intent_checkpoint_id:
            # The exact bound intent: the one controlled missing
            # bundle — the real verifier's existing fail-closed
            # absent-evidence rejection fires here.
            return None
        # Any other checkpoint id is ordinary absence, exactly as in
        # the genuine source.
        return None


def _verify_prepare_effect_once(request: dict) -> tuple:
    """The one read-only PREPARE effect-proof boundary (06C).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Reads the requested registered
    occurrence, its exact already existing sequence-1 PREPARE INTENT
    prefix, and the one already committed C1 manifest record through
    the real strict repository, builds the one
    ``VerifySidecarPrepareEffectRequest`` whose every field is an
    expectation copied from those durable reads, and calls the real
    existing ``SidecarPrepareEffectVerifier.verify_prepare_effect``
    exactly once over the narrow read-only source — the genuine c3a
    producer and c2a assembler replays, the record/scene binding and
    ownership/time fences, and the reconstructed-to-committed manifest
    identity requirement all run inside the verifier. This helper runs
    neither the producer, the assembler, nor the persistence service,
    appends no checkpoint, and persists nothing; the only return value
    is the fixed five-field safe identifier tuple, and the store
    handle is closed on every path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_effect_proof import (
        SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        SidecarPrepareEffectVerifier,
        SidecarPrepareEffectVerifierIdentity,
        VerifySidecarPrepareEffectRequest,
    )
    from trader.persistence.store import CandidateStore

    # The one controlled source routing: the missing-evidence mode
    # swaps exactly the evidence read for its controlled-absence
    # subclass (the occurrence and manifest reads stay the same real
    # durable reads); every other verify mode keeps the genuine source.
    source_class = (
        _V3_06CMissingEvidenceProofSource
        if request["port_mode"]
        == PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE
        else _V3_06CIsolatedPrepareEffectProofSource
    )
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06C typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            raise ValueError(
                "the V3-06C typed-port request names an occurrence "
                "without the exact sequence-1 prepare intent prefix; "
                "the application port fails closed"
            ) from None
        intent = checkpoints[0]
        record = repository.get_prepare_manifest(request["occurrence_id"])
        if record is None:
            raise ValueError(
                "the V3-06C typed-port request names an occurrence with "
                "no committed prepare manifest; the application port "
                "fails closed"
            ) from None
        proof = SidecarPrepareEffectVerifier(
            source_class(repository, request["occurrence_id"])
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=(
                    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
                occurrence_id=occurrence.occurrence_id,
                parent_job_identity=occurrence.parent_job.identity,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
                phase=intent.phase,
                intent_idempotency_key=intent.idempotency_key,
                operation_key=intent.operation_key,
                evidence=intent.evidence,
                expected_manifest_id=record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    record.manifest.manifest_fingerprint
                ),
            )
        )
        # Fixed successful boundary: the one application verifier call
        # returned without raising, before the finally cleanup below
        # runs (the marker is written only here, never on its raise
        # paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    return (
        proof.proof_id,
        proof.proof_fingerprint,
        proof.manifest.manifest_id,
        proof.manifest.manifest_fingerprint,
        proof.intent_checkpoint_id,
    )


#: The fixed absent-identifier literal of the one 06D result tuple: the
#: two safe-identifier fields carry this exact empty literal for every
#: zero-write disposition (no checkpoint exists to name), never a
#: derived, echoed, or absent-marked value.
COMPLETION_ABSENT_IDENTIFIER = ""


def _complete_prepare_once(request: dict) -> tuple:
    """The one proof-gated PREPARE completion boundary (06D).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Strictly reads the same durable
    scene the 06C boundary reads — the requested registered
    occurrence, its exact sequence-1 PREPARE INTENT prefix, and the
    one already committed C1 manifest record — through the real
    strict repository, mints one genuine ``SidecarPrepareEffectProof``
    by calling the real existing
    ``SidecarPrepareEffectVerifier.verify_prepare_effect`` exactly
    once over the same narrow 06C read-only proof source (never the
    identifier-only 06C helper), and then — inside the same one open
    store, while the task is running and before the store closes —
    passes that exact in-memory minted proof plus the caller's
    ownership/time capability straight to the existing
    ``SidecarPrepareCompletionService.complete_prepare`` through one
    ``CompleteSidecarPrepareRequest`` whose only caller-supplied
    values are the request's attempt count and claim token plus one
    occurrence time (the request's parsed instant on the success row;
    the strictly derived durable ``lease_until`` on the lease-fence
    row). The minted proof, its private verifier capability,
    the completion request, and the full c3c result are never
    serialized, copied, reconstructed, or returned: the only return
    value is the fixed three-field safe tuple — the c3c typed
    disposition value (the frozen closed classification vocabulary)
    plus the committed sequence-2 checkpoint id and semantic
    fingerprint for the committed disposition, fixed empty literals
    for every zero-write disposition — which is the one permitted
    bounded result that may cross the task/flow boundary and be
    persisted by the dedicated 06D flow. The two 06D modes share this
    one code path with exactly one derivation branch: the lease-fence
    row derives its occurrence time from the strictly read durable
    ``lease_until`` of the occurrence's parent job (failing closed
    when the parent holds no lease) instead of trusting the request's
    ``occurred_at``, so equality at the lease boundary is guaranteed
    against durable truth and the unchanged real repository fence
    inside the unchanged real service alone yields the
    ``ownership_or_time_fence_rejected`` zero-write classification;
    the success row keeps the request's parsed occurrence time.
    The store handle is closed on every path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_completion import (
        CompleteSidecarPrepareRequest,
        SidecarPrepareCompletionService,
    )
    from trader.application.sidecar_prepare_effect_proof import (
        SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        SidecarPrepareEffectVerifier,
        SidecarPrepareEffectVerifierIdentity,
        VerifySidecarPrepareEffectRequest,
    )
    from trader.persistence.store import CandidateStore

    occurred_at = _parse_request_utc(request["occurred_at"])
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06D typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            raise ValueError(
                "the V3-06D typed-port request names an occurrence "
                "without the exact sequence-1 prepare intent prefix; "
                "the application port fails closed"
            ) from None
        intent = checkpoints[0]
        record = repository.get_prepare_manifest(request["occurrence_id"])
        if record is None:
            raise ValueError(
                "the V3-06D typed-port request names an occurrence with "
                "no committed prepare manifest; the application port "
                "fails closed"
            ) from None
        if request["port_mode"] == PORT_MODE_COMPLETE_PREPARE_LEASE_FENCE:
            # The lease-fence row's occurrence time is derived from the
            # strictly read durable ``lease_until`` of the real
            # occurrence's parent job — never trusted from the request
            # text — so equality at the lease boundary is guaranteed
            # against durable truth; an unleased parent fails closed
            # here before any verifier or service call.
            lease_until = occurrence.parent_job.lease_until
            if lease_until is None:
                raise ValueError(
                    "the V3-06D typed-port request names an occurrence "
                    "whose parent job holds no lease; the application "
                    "port fails closed"
                ) from None
            occurred_at = lease_until
        # The genuine c3b verifier, exactly as in 06C: one real
        # verifier construction over the same narrow 06C proof source,
        # one verify call whose every field is an expectation copied
        # from the durable reads above. The minted proof exists only
        # in this task's memory from here on.
        proof = SidecarPrepareEffectVerifier(
            _V3_06CIsolatedPrepareEffectProofSource(
                repository, request["occurrence_id"]
            )
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=(
                    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
                occurrence_id=occurrence.occurrence_id,
                parent_job_identity=occurrence.parent_job.identity,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
                phase=intent.phase,
                intent_idempotency_key=intent.idempotency_key,
                operation_key=intent.operation_key,
                evidence=intent.evidence,
                expected_manifest_id=record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    record.manifest.manifest_fingerprint
                ),
            )
        )
        # The exact in-memory proof plus the ownership/time capability,
        # straight to the existing c3c service over the same open
        # store's strict repository port — no serialization, copy, or
        # reconstruction of the proof, its capability, or the request.
        result = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        # Fixed successful boundary: the one application completion
        # call returned without raising, before the finally cleanup
        # below runs (the marker is written only here, never on its
        # raise paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    checkpoint = result.checkpoint
    return (
        result.disposition.value,
        (
            checkpoint.checkpoint_id
            if checkpoint is not None
            else COMPLETION_ABSENT_IDENTIFIER
        ),
        (
            checkpoint.semantic_fingerprint
            if checkpoint is not None
            else COMPLETION_ABSENT_IDENTIFIER
        ),
    )


#: The fixed absent-identifier literal of the one 06E result tuple: the
#: two safe-identifier fields carry this exact empty literal for every
#: zero-write C4A disposition (no sequence-3 checkpoint exists to
#: name), never a derived, echoed, or absent-marked value.
SPAWN_ABSENT_IDENTIFIER = ""


def _issue_spawn_intent_once(request: dict) -> tuple:
    """The one proof-gated SPAWN INTENT issuance boundary (06E).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Inside the one open store, while
    the task is running and before the store closes, the complete real
    chain runs in this one process with no Prefect serialization
    anywhere between its steps: the same strict durable reads as the
    06D boundary (the requested registered occurrence, its exact
    sequence-1 PREPARE INTENT prefix, and the one already committed C1
    manifest record) feed the real existing c3b verifier exactly as in
    06C/06D to mint one genuine ``SidecarPrepareEffectProof``; the
    exact in-memory minted proof plus the caller's ownership/time
    capability go straight to the existing real c3c
    ``SidecarPrepareCompletionService.complete_prepare`` — exactly one
    call, the genuine prerequisite sequence-2 PREPARE ``COMPLETED``
    write; one further strict repository read observes the resulting
    legal sequence-2 checkpoint as the C4A precondition/baseline,
    failing closed unless the durable prefix is exactly the complete
    committed completion semantics — the exact sequence-2 PREPARE
    COMPLETED boundary of the occurrence and parent, the authorized
    attempt count, the exact C3C occurrence time, the completion record
    identity, and the sequence-1 predecessor pair — and the post-C3C
    committed manifest still equals the manifest record read before
    completion; and the exact ORIGINAL completion object the c3c call
    returned — never a copy, clone, reconstruction, or serialization —
    is passed directly into the existing real c4a
    ``SidecarSpawnIntentIssuanceService.issue_spawn_intent`` through
    one ``IssueSidecarSpawnIntentRequest`` built only from the
    request's attempt count and claim token plus one occurrence time.
    The two 06E modes share this one code path with exactly one
    derivation branch: the lease-fence row derives the C4A occurrence
    time from the strictly read durable ``lease_until`` of the
    baseline occurrence's parent job (failing closed when the parent
    holds no lease) while the preceding C3C call always keeps the
    request's parsed valid leased instant, so equality at the lease
    boundary is guaranteed against durable truth and the unchanged
    real repository fence inside the unchanged real c4a service alone
    yields the zero-write ``ownership_or_time_fence_rejected``
    classification; the success row keeps the request's parsed
    occurrence time for both calls. The minted proof, its private
    verifier capability, the completion request, the original
    completion object and its one-object capability, the C4A request,
    and the full C4A result are never serialized, copied,
    reconstructed, or returned: the only return value is the fixed
    three-field safe tuple — the C4A typed disposition value plus the
    committed sequence-3 checkpoint id and semantic fingerprint for
    the committed disposition, fixed empty literals for every
    zero-write disposition. The store handle is closed on every path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_completion import (
        CompleteSidecarPrepareRequest,
        SidecarPrepareCompletionService,
    )
    from trader.application.sidecar_prepare_effect_proof import (
        SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        SidecarPrepareEffectVerifier,
        SidecarPrepareEffectVerifierIdentity,
        VerifySidecarPrepareEffectRequest,
    )
    from trader.application.sidecar_spawn_intent import (
        IssueSidecarSpawnIntentRequest,
        SidecarSpawnIntentIssuanceService,
    )
    from trader.persistence.store import CandidateStore

    occurred_at = _parse_request_utc(request["occurred_at"])
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06E typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            raise ValueError(
                "the V3-06E typed-port request names an occurrence "
                "without the exact sequence-1 prepare intent prefix; "
                "the application port fails closed"
            ) from None
        intent = checkpoints[0]
        record = repository.get_prepare_manifest(request["occurrence_id"])
        if record is None:
            raise ValueError(
                "the V3-06E typed-port request names an occurrence with "
                "no committed prepare manifest; the application port "
                "fails closed"
            ) from None
        # The genuine c3b verifier, exactly as in 06C/06D: one real
        # verifier construction over the same narrow 06C proof source,
        # one verify call whose every field is an expectation copied
        # from the durable reads above. The minted proof exists only
        # in this task's memory from here on.
        proof = SidecarPrepareEffectVerifier(
            _V3_06CIsolatedPrepareEffectProofSource(
                repository, request["occurrence_id"]
            )
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=(
                    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
                occurrence_id=occurrence.occurrence_id,
                parent_job_identity=occurrence.parent_job.identity,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
                phase=intent.phase,
                intent_idempotency_key=intent.idempotency_key,
                operation_key=intent.operation_key,
                evidence=intent.evidence,
                expected_manifest_id=record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    record.manifest.manifest_fingerprint
                ),
            )
        )
        # The exact in-memory proof plus the ownership/time capability,
        # straight to the existing real c3c service over the same open
        # store's strict repository port — exactly one call, the
        # genuine prerequisite sequence-2 PREPARE COMPLETED write. The
        # returned completion object is the one original object.
        completion = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        # The strict C4A precondition observation: one further strict
        # repository read must observe the resulting legal sequence-2
        # checkpoint as the current durable prefix — the exact
        # sequence-2 PREPARE COMPLETED boundary of this occurrence and
        # parent, the request's authorized attempt count, the exact
        # C3C occurrence time semantics, the complete binding to the
        # committed completion, and the exact predecessor pair binding
        # it to the sequence-1 intent — and the post-C3C committed
        # manifest must still equal the manifest record read before
        # completion; never trusting the in-memory result object
        # alone.
        completion_record = completion.checkpoint
        if completion_record is None:
            raise ValueError(
                "the V3-06E typed-port prerequisite prepare completion "
                "made no committed sequence-2 write; the application "
                "port fails closed"
            ) from None
        baseline = repository.get(request["occurrence_id"])
        if baseline is None:
            raise ValueError(
                "the V3-06E typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline_checkpoints = baseline.checkpoints
        if (
            len(baseline_checkpoints) != 2
            or baseline_checkpoints[1].sequence != 2
            or baseline_checkpoints[1].phase != "prepare"
            or baseline_checkpoints[1].kind != "completed"
            or baseline_checkpoints[1].occurrence_id
            != request["occurrence_id"]
            or baseline_checkpoints[1].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline_checkpoints[1].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline_checkpoints[1].occurred_at != occurred_at
            or baseline_checkpoints[1].checkpoint_id
            != completion_record.checkpoint_id
            or baseline_checkpoints[1].semantic_fingerprint
            != completion_record.semantic_fingerprint
            or baseline_checkpoints[1].predecessor_checkpoint_id
            != intent.checkpoint_id
            or baseline_checkpoints[1].predecessor_fingerprint
            != intent.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06E typed-port observed durable state without "
                "the exact legal sequence-2 completion baseline; the "
                "application port fails closed"
            ) from None
        baseline_manifest = repository.get_prepare_manifest(
            request["occurrence_id"]
        )
        if (
            baseline_manifest is None
            or baseline_manifest.manifest.manifest_id
            != record.manifest.manifest_id
            or baseline_manifest.manifest.manifest_fingerprint
            != record.manifest.manifest_fingerprint
        ):
            raise ValueError(
                "the V3-06E typed-port observed a post-completion "
                "committed manifest differing from the manifest read "
                "before completion; the application port fails closed"
            ) from None
        spawn_occurred_at = occurred_at
        if request["port_mode"] == PORT_MODE_ISSUE_SPAWN_INTENT_LEASE_FENCE:
            # The lease-fence row's C4A occurrence time is derived from
            # the strictly read durable ``lease_until`` of the baseline
            # occurrence's parent job — never trusted from the request
            # text — so equality at the lease boundary is guaranteed
            # against durable truth; an unleased parent fails closed
            # here before any C4A call. The preceding C3C call above
            # always keeps the request's valid leased instant.
            lease_until = baseline.parent_job.lease_until
            if lease_until is None:
                raise ValueError(
                    "the V3-06E typed-port request names an occurrence "
                    "whose parent job holds no lease; the application "
                    "port fails closed"
                ) from None
            spawn_occurred_at = lease_until
        # The exact ORIGINAL completion object the c3c call returned —
        # no serialization, copy, or reconstruction of it, its
        # capability, or the request — straight to the existing real
        # c4a service over the same open store's strict repository
        # port.
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(
            IssueSidecarSpawnIntentRequest(
                prepare_completion=completion,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=spawn_occurred_at,
                claim_token=request["claim_token"],
            )
        )
        # Fixed successful boundary: the one application issuance call
        # returned without raising, before the finally cleanup below
        # runs (the marker is written only here, never on its raise
        # paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    spawn_checkpoint = result.checkpoint
    return (
        result.disposition.value,
        (
            spawn_checkpoint.checkpoint_id
            if spawn_checkpoint is not None
            else SPAWN_ABSENT_IDENTIFIER
        ),
        (
            spawn_checkpoint.semantic_fingerprint
            if spawn_checkpoint is not None
            else SPAWN_ABSENT_IDENTIFIER
        ),
    )


#: The one fixed one-based unit ordinal of the spawn unit whose
#: ``REQUESTED`` fact the 06F boundary records: the seeded synthetic
#: scene commits exactly one non-empty manifest whose ordered
#: descriptor inventory holds exactly two units (the real producer's
#: fixed Judge A/Judge B packet pair), and this boundary durably
#: selects exactly one unit of that inventory — the first (a zero-unit
#: descriptor rejects at request construction before any port call).
_REQUEST_SPAWN_ATTEMPT_UNIT_ORDINAL = 1


def _request_spawn_attempt_once(request: dict) -> tuple:
    """The one proof-gated SPAWN attempt-request boundary (06F).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Inside the one open store, while
    the task is running and before the store closes, the same genuine
    predecessor chain the 06E boundary runs executes first with no
    Prefect serialization anywhere between its steps: the same strict
    durable reads feed the real existing c3b verifier exactly as in
    06C/06D/06E to mint one genuine ``SidecarPrepareEffectProof``; the
    exact in-memory minted proof plus the caller's ownership/time
    capability go straight to the existing real c3c
    ``SidecarPrepareCompletionService.complete_prepare`` — exactly one
    call, the genuine prerequisite sequence-2 PREPARE ``COMPLETED``
    write; one further strict repository read observes the resulting
    legal sequence-2 checkpoint as the C4A precondition/baseline
    exactly as in 06E; and the exact ORIGINAL completion object the
    c3c call returned goes straight to the existing real c4a
    ``SidecarSpawnIntentIssuanceService.issue_spawn_intent`` through
    one ``IssueSidecarSpawnIntentRequest`` whose occurrence time is
    always the request's valid leased instant — both 06F modes need
    the genuine committed sequence-3 baseline. One further strict
    repository read then observes that prefix-3 baseline directly,
    failing closed unless the durable chain ends at exactly the
    sequence-3 (spawn, intent) row the C4A result committed — the
    exact checkpoint identity, predecessor pair, attempt count, and
    occurrence time — and the committed manifest is unchanged; never
    trusting the in-memory C4A result object alone. The exact
    ORIGINAL C4A result object — never a copy, clone,
    reconstruction, or serialization — is then passed directly into
    the existing real c4b1
    ``SidecarSpawnAttemptRequestService.request_spawn_attempt``
    through one ``RequestSidecarSpawnAttempt`` built only from the
    fixed one-based unit ordinal, the request's attempt count and
    claim token, and one requested time. The two 06F modes share this
    one code path with exactly one derivation branch: the fence row
    derives its requested time from the strictly read durable
    ``lease_until`` of the prefix-3 baseline occurrence's parent job
    (failing closed when the parent holds no lease) instead of
    trusting the request's ``occurred_at``, so equality at the lease
    boundary is guaranteed against durable truth and the unchanged
    real repository fence inside the unchanged real c4b1 service
    alone rejects the request with zero C4B1 writes — the typed
    ``SidecarSpawnAttemptRejection`` propagates unchanged and nothing
    is returned; the success row keeps the request's parsed instant.
    The minted proof, its private verifier capability, the completion
    request, the original completion object and its one-object
    capability, the C4A request and result objects, the C4B1 request
    value, the minted persistence command, and the full record are
    never serialized, copied, reconstructed, or returned: the only
    return value is the fixed four-field safe tuple — the fixed
    ``requested`` classification plus the three minimum non-secret
    durable request identifiers (attempt id, semantic fingerprint,
    and selected unit id). The store handle is closed on every path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_completion import (
        CompleteSidecarPrepareRequest,
        SidecarPrepareCompletionService,
    )
    from trader.application.sidecar_prepare_effect_proof import (
        SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        SidecarPrepareEffectVerifier,
        SidecarPrepareEffectVerifierIdentity,
        VerifySidecarPrepareEffectRequest,
    )
    from trader.application.sidecar_spawn_attempt_request import (
        RequestSidecarSpawnAttempt,
        SidecarSpawnAttemptRequestService,
    )
    from trader.application.sidecar_spawn_intent import (
        IssueSidecarSpawnIntentRequest,
        SidecarSpawnIntentIssuanceService,
    )
    from trader.persistence.store import CandidateStore

    occurred_at = _parse_request_utc(request["occurred_at"])
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06F typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            raise ValueError(
                "the V3-06F typed-port request names an occurrence "
                "without the exact sequence-1 prepare intent prefix; "
                "the application port fails closed"
            ) from None
        intent = checkpoints[0]
        record = repository.get_prepare_manifest(request["occurrence_id"])
        if record is None:
            raise ValueError(
                "the V3-06F typed-port request names an occurrence with "
                "no committed prepare manifest; the application port "
                "fails closed"
            ) from None
        # The genuine c3b verifier, exactly as in 06C/06D/06E: one real
        # verifier construction over the same narrow 06C proof source,
        # one verify call whose every field is an expectation copied
        # from the durable reads above. The minted proof exists only
        # in this task's memory from here on.
        proof = SidecarPrepareEffectVerifier(
            _V3_06CIsolatedPrepareEffectProofSource(
                repository, request["occurrence_id"]
            )
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=(
                    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
                occurrence_id=occurrence.occurrence_id,
                parent_job_identity=occurrence.parent_job.identity,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
                phase=intent.phase,
                intent_idempotency_key=intent.idempotency_key,
                operation_key=intent.operation_key,
                evidence=intent.evidence,
                expected_manifest_id=record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    record.manifest.manifest_fingerprint
                ),
            )
        )
        # The exact in-memory proof plus the ownership/time capability,
        # straight to the existing real c3c service over the same open
        # store's strict repository port — exactly one call, the
        # genuine prerequisite sequence-2 PREPARE COMPLETED write. The
        # returned completion object is the one original object.
        completion = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        completion_record = completion.checkpoint
        if completion_record is None:
            raise ValueError(
                "the V3-06F typed-port prerequisite prepare completion "
                "made no committed sequence-2 write; the application "
                "port fails closed"
            ) from None
        baseline = repository.get(request["occurrence_id"])
        if baseline is None:
            raise ValueError(
                "the V3-06F typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline_checkpoints = baseline.checkpoints
        if (
            len(baseline_checkpoints) != 2
            or baseline_checkpoints[1].sequence != 2
            or baseline_checkpoints[1].phase != "prepare"
            or baseline_checkpoints[1].kind != "completed"
            or baseline_checkpoints[1].occurrence_id
            != request["occurrence_id"]
            or baseline_checkpoints[1].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline_checkpoints[1].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline_checkpoints[1].occurred_at != occurred_at
            or baseline_checkpoints[1].checkpoint_id
            != completion_record.checkpoint_id
            or baseline_checkpoints[1].semantic_fingerprint
            != completion_record.semantic_fingerprint
            or baseline_checkpoints[1].predecessor_checkpoint_id
            != intent.checkpoint_id
            or baseline_checkpoints[1].predecessor_fingerprint
            != intent.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06F typed-port observed durable state without "
                "the exact legal sequence-2 completion baseline; the "
                "application port fails closed"
            ) from None
        # The exact ORIGINAL completion object — no serialization,
        # copy, or reconstruction — straight to the existing real c4a
        # service over the same open store's strict repository port.
        # Both 06F modes keep the request's valid leased instant here:
        # the genuine committed sequence-3 baseline is this boundary's
        # prerequisite in both rows.
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(
            IssueSidecarSpawnIntentRequest(
                prepare_completion=completion,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        spawn_record = result.checkpoint
        if spawn_record is None:
            raise ValueError(
                "the V3-06F typed-port prerequisite spawn intent made "
                "no committed sequence-3 write; the application port "
                "fails closed"
            ) from None
        # The strict prefix-3 baseline observation: one further strict
        # repository read must observe the resulting legal sequence-3
        # checkpoint as the current durable prefix — the exact
        # sequence-3 SPAWN INTENT boundary of this occurrence and
        # parent, bound to the observed sequence-2 completion through
        # the exact predecessor pair — and the committed manifest must
        # still equal the manifest record read before completion;
        # never trusting the in-memory C4A result object alone.
        baseline3 = repository.get(request["occurrence_id"])
        if baseline3 is None:
            raise ValueError(
                "the V3-06F typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline3_checkpoints = baseline3.checkpoints
        if (
            len(baseline3_checkpoints) != 3
            or baseline3_checkpoints[2].sequence != 3
            or baseline3_checkpoints[2].phase != "spawn"
            or baseline3_checkpoints[2].kind != "intent"
            or baseline3_checkpoints[2].occurrence_id
            != request["occurrence_id"]
            or baseline3_checkpoints[2].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline3_checkpoints[2].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline3_checkpoints[2].occurred_at != occurred_at
            or baseline3_checkpoints[2].checkpoint_id
            != spawn_record.checkpoint_id
            or baseline3_checkpoints[2].semantic_fingerprint
            != spawn_record.semantic_fingerprint
            or baseline3_checkpoints[2].predecessor_checkpoint_id
            != completion_record.checkpoint_id
            or baseline3_checkpoints[2].predecessor_fingerprint
            != completion_record.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06F typed-port observed durable state without "
                "the exact legal sequence-3 spawn-intent baseline; the "
                "application port fails closed"
            ) from None
        baseline3_manifest = repository.get_prepare_manifest(
            request["occurrence_id"]
        )
        if (
            baseline3_manifest is None
            or baseline3_manifest.manifest.manifest_id
            != record.manifest.manifest_id
            or baseline3_manifest.manifest.manifest_fingerprint
            != record.manifest.manifest_fingerprint
        ):
            raise ValueError(
                "the V3-06F typed-port observed a post-spawn committed "
                "manifest differing from the manifest read before "
                "completion; the application port fails closed"
            ) from None
        requested_at = occurred_at
        if request["port_mode"] == PORT_MODE_REQUEST_SPAWN_ATTEMPT_LEASE_FENCE:
            # The fence row's requested time is derived from the
            # strictly read durable ``lease_until`` of the prefix-3
            # baseline occurrence's parent job — never trusted from the
            # request text — so equality at the lease boundary is
            # guaranteed against durable truth; an unleased parent
            # fails closed here before any C4B1 call. Both the C3C and
            # C4A calls above always keep the request's valid leased
            # instant.
            lease_until = baseline3.parent_job.lease_until
            if lease_until is None:
                raise ValueError(
                    "the V3-06F typed-port request names an occurrence "
                    "whose parent job holds no lease; the application "
                    "port fails closed"
                ) from None
            requested_at = lease_until
        # The exact ORIGINAL C4A result object — no serialization,
        # copy, or reconstruction of it, its capability, or the request
        # — straight to the existing real c4b1 service over the same
        # open store's strict repository port. A fence-row rejection
        # propagates the unchanged typed rejection from here with zero
        # C4B1 writes; the success row returns the one record.
        attempt_record = SidecarSpawnAttemptRequestService(
            repository
        ).request_spawn_attempt(
            RequestSidecarSpawnAttempt(
                spawn_intent_result=result,
                unit_ordinal=_REQUEST_SPAWN_ATTEMPT_UNIT_ORDINAL,
                expected_attempt_count=request["expected_attempt_count"],
                requested_at=requested_at,
                claim_token=request["claim_token"],
            )
        )
        # Fixed successful boundary: the one application request call
        # returned without raising, before the finally cleanup below
        # runs (the marker is written only here, never on its raise
        # paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    spawn_attempt = attempt_record.request
    return (
        spawn_attempt.state,
        spawn_attempt.attempt_id,
        spawn_attempt.request_fingerprint,
        spawn_attempt.unit_id,
    )


#: The fixed synthetic provider identity of the one in-memory stub
#: provider of the 06G boundary (a bare literal, never composed from
#: request or store values).
_SPAWN_PROVIDER_OUTCOME_PROVIDER_ID = "hermetic-fixture-provider"

#: The fixed synthetic adapter identity of the one in-memory stub
#: provider of the 06G boundary (a bare literal, never composed from
#: request or store values).
_SPAWN_PROVIDER_OUTCOME_ADAPTER_ID = "hermetic-fixture-adapter"

#: The one fixed synthetic external handle the stub provider's single
#: ACCEPTED evidence carries (a bare literal, never composed from
#: request or store values).
_SPAWN_PROVIDER_OUTCOME_EXTERNAL_HANDLE = "hermetic-fixture-spawn-handle"

#: The one fixed DISTINCT second synthetic external handle the 06K
#: accepted-row's ordinal-2 stub provider's single ACCEPTED evidence
#: carries: unit one keeps the 06G handle above, so the two-unit
#: all-accepted inventory proves two genuinely distinct fixed handles.
_SPAWN_COMPLETION_SECOND_EXTERNAL_HANDLE = "hermetic-fixture-spawn-handle-two"

#: The fixed absent-identifier literals of the 06K zero-write
#: rejected-units blocker row's safe tuple (the 06D/06E zero-write
#: discipline): no committed sequence-4 record exists to name.
SPAWN_COMPLETION_ABSENT_IDENTIFIER = ""

#: The fixed projected classification literal of the additive V3-06L
#: projection summary: the unchanged real c4d1 pure projector returned
#: its complete ordered per-unit specifications over the genuine
#: committed completion.
SPAWN_COMPLETION_PROJECTION_PROJECTED = "projected"

#: The fixed not-projected classification literal of the additive
#: V3-06L projection summary: the projector fail-closed rejected the
#: typed zero-write blocked completion with no specifications.
SPAWN_COMPLETION_PROJECTION_NOT_PROJECTED = "not_projected"

#: The fixed fail-closed not-genuine rejection text mirrored verbatim
#: from the frozen c4d1 module's fixed value-free message (the
#: shared-literal discipline: if the two copies ever drift, the
#: equality check below fails closed; the text is compared, never
#: stored, logged, or rendered). A genuine typed blocked completion —
#: a zero-write disposition with no checkpoint and no capability —
#: fails the projector's genuine committed-result handoff first, so
#: this is the one fixed classification the 06L rejected row proves.
SPAWN_COMPLETION_PROJECTION_REJECTION_TEXT = (
    "project_sidecar_child_job_specs requires one genuine committed "
    "spawn completion result minted by the completion service over "
    "proven durable facts"
)

SPAWN_COMPLETION_ENVELOPE_POLICY_DERIVED = "derived"
SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED = "rejected"
SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTION_TEXT = (
    "the child envelope policy requires one genuine committed spawn "
    "completion result minted by the completion service over proven "
    "durable facts"
)
SPAWN_COMPLETION_ENVELOPE_POLICY_PARENT_REJECTION_TEXT = (
    "the child envelope policy requires the exact durable daily-review "
    "sidecar parent DomainJob of the genuine completion's occurrence"
)

#: The one fixed publication classification literal of the additive
#: V3-06N publication summary: the unchanged real d4b2b2b writer
#: returned its sole ``COMMITTED`` disposition over the exact genuine
#: completion, the one fixed preselected ordinal, and the
#: fixture-fresh initialized private root — once on the fresh
#: publication and once on the exact same-request replay.
SPAWN_COMPLETION_INPUT_PUBLICATION_PUBLISHED = "published"

#: The one fixed classification literal of the additive V3-06T durable
#: sidecar audit step (mirrored by the PoC test module's own constant):
#: the real strictly read-only e1d/e1e2 full-batch composition — the
#: one existing ``audit_sidecar_prepare_spawn_evidence_full_batch``
#: entry over this run's already-legally-open isolated store through
#: its narrow public read port — re-verified the exact final durable
#: structure of this same lifecycle inside this same task process,
#: with complete-row and authorization-file observers proving zero
#: mutation. Same-process evidence only; never a claim that any
#: post-exit reader ran the composition itself.
SPAWN_COMPLETION_DURABLE_FULL_BATCH_AUDIT_VERIFIED = (
    "full_batch_audit_verified"
)

#: The one fixed preselected unit ordinal the V3-06N mode publishes,
#: its sibling ordinal (whose publication must stay typed-absent),
#: and the one controlled invalid built-in integer ordinal of the
#: zero-write bad-request proof (an exact ``int`` strictly outside
#: the two-unit descriptor inventory).
_SPAWN_COMPLETION_INPUT_PUBLICATION_ORDINAL = 1
_SPAWN_COMPLETION_INPUT_PUBLICATION_OTHER_ORDINAL = 2
_SPAWN_COMPLETION_INPUT_PUBLICATION_INVALID_ORDINAL = 3

#: The one fixed directory name of the fixture-fresh private content
#: root the V3-06N mode initializes beneath the temporary scenario
#: root that holds the isolated V3 store (a bare literal, never
#: composed from any request or store value).
_SPAWN_COMPLETION_INPUT_PUBLICATION_ROOT_NAME = (
    "v3-06n-child-input-root"
)
_SPAWN_COMPLETION_CHILD_REGISTRATION_ROOT_NAME = (
    "v3-06o-child-input-root"
)

#: The fixed ordinal-argument rejection text mirrored verbatim from
#: the frozen d4b1 module's ordinal fixed message (the shared-literal
#: discipline: if the two copies ever drift, the equality check below
#: fails closed; the text is compared, never stored, logged, or
#: rendered).
SPAWN_COMPLETION_INPUT_PUBLICATION_ORDINAL_REJECTION_TEXT = (
    "the child input content derivation requires one exact built-in "
    "integer unit ordinal present exactly once in the complete "
    "descriptor inventory of the genuine completion"
)

#: The two fixed absent-leaf rejection texts mirrored verbatim from
#: the frozen read-only persistence seam (whichever of the two the
#: strict resolver takes, the other unit's publication is proven
#: typed-absent and value-free).
SPAWN_COMPLETION_INPUT_PUBLICATION_ABSENT_TEXTS = frozenset(
    {
        "the exact child-inputs content subtree and shard directory of "
        "the selected root must already exist as ordinary non-reparse "
        "directories; the read creates nothing",
        "the child input content file could not be opened or read; no "
        "bytes are returned and nothing is created or repaired",
    }
)

#: The fixed replay classification literal of the 06G safe tuple: the
#: second executor execution returned the already durable outcome
#: through the existing replay containment with zero provider calls.
SPAWN_PROVIDER_OUTCOME_REPLAYED_CLASSIFICATION = "replayed"


class _V3_06GFixedResponseStubProvider:
    """The one narrow in-memory fixed-response stub provider (06G).

    Pure test-fixture wiring around the real executor: the immutable
    ``binding`` property returns one fixed genuine
    ``SidecarSpawnProviderBinding`` value built from the fixture's two
    fixed synthetic identity literals, and the one ``spawn`` method
    counts its own invocations in one in-memory integer and returns
    one fixed synthetic ``ACCEPTED`` ``SidecarSpawnProviderEvidence``
    — the exact provider request it received echoed back unchanged,
    the one fixed accepted decision, the request's own dispatch time
    as the observation time, and the one fixed synthetic external
    handle. There is no network, process, credential, filesystem,
    session, or any other external IO anywhere in this class, and no
    second method, retry, status lookup, cancel, or fallback: the
    unchanged real C4B2 executor alone decides what one invocation
    observes. It is never serialized, returned, or rendered outside
    the one task process that constructs it.
    """

    __slots__ = ("_binding", "spawn_calls")

    def __init__(self) -> None:
        from trader.persistence.sidecar_spawn_provider_outcome import (
            build_sidecar_spawn_provider_binding,
        )

        self._binding = build_sidecar_spawn_provider_binding(
            provider_id=_SPAWN_PROVIDER_OUTCOME_PROVIDER_ID,
            adapter_id=_SPAWN_PROVIDER_OUTCOME_ADAPTER_ID,
        )
        self.spawn_calls = 0

    @property
    def binding(self):
        return self._binding

    def spawn(self, request):
        from trader.application.sidecar_spawn_provider_outcome import (
            SidecarSpawnProviderDecision,
            SidecarSpawnProviderEvidence,
        )

        self.spawn_calls += 1
        return SidecarSpawnProviderEvidence(
            request=request,
            decision=SidecarSpawnProviderDecision.ACCEPTED,
            observed_at=request.dispatch_at,
            external_handle=_SPAWN_PROVIDER_OUTCOME_EXTERNAL_HANDLE,
        )


class _V3_06JFixedRejectedResponseStubProvider(
    _V3_06GFixedResponseStubProvider
):
    """The one in-memory fixed REJECTED C4B2 response for unit two."""

    __slots__ = ()

    def spawn(self, request):
        from trader.application.sidecar_spawn_provider_outcome import (
            SidecarSpawnProviderDecision,
            SidecarSpawnProviderEvidence,
        )

        self.spawn_calls += 1
        return SidecarSpawnProviderEvidence(
            request=request,
            decision=SidecarSpawnProviderDecision.REJECTED,
            observed_at=request.dispatch_at,
        )


class _V3_06KFixedAcceptedResponseStubProvider(
    _V3_06GFixedResponseStubProvider
):
    """The one in-memory fixed second ACCEPTED C4B2 response (06K).

    Identical pure hermetic wiring to the 06G stub — the same fixed
    genuine provider binding, one in-memory invocation counter, the
    exact provider request echoed back unchanged, the request's own
    dispatch time as the observation time — with the single
    difference being the one fixed DISTINCT second synthetic external
    handle, so the two-unit all-accepted inventory of the 06K
    completion row carries two genuinely distinct fixed handles. No
    network, process, credential, filesystem, or other external IO
    exists anywhere in this class.
    """

    __slots__ = ()

    def spawn(self, request):
        from trader.application.sidecar_spawn_provider_outcome import (
            SidecarSpawnProviderDecision,
            SidecarSpawnProviderEvidence,
        )

        self.spawn_calls += 1
        return SidecarSpawnProviderEvidence(
            request=request,
            decision=SidecarSpawnProviderDecision.ACCEPTED,
            observed_at=request.dispatch_at,
            external_handle=_SPAWN_COMPLETION_SECOND_EXTERNAL_HANDLE,
        )


class _V3_06IIsolatedSpawnEffectProofSource:
    """The one narrow read-only terminal spawn-effect proof source
    (V3-06I).

    Implements the frozen ``SidecarSpawnEffectProofReadSource`` protocol
    over exactly the real strict ``DailyReviewSidecarRepository`` port
    of the one isolated store the test-owned request names: the c4b2
    authorization read, the c4b2 original outcome read, and the bounded
    c4b3a observation history read are all REAL durable reads delegated
    to the repository unchanged, each counted in one in-memory integer
    so the 06G/06H boundaries prove the verifier performed exactly the
    three strict reads and no additional call. There is no write, no
    second store, no provider port, no clock, and no synthetic input
    anywhere in this class: it is test fixture wiring around real
    durable reads, never a production source and never a new
    persistence authority, and it is never serialized, returned, or
    rendered outside the one task process that constructs it.
    """

    __slots__ = (
        "_repository",
        "attempt_reads",
        "outcome_reads",
        "history_reads",
    )

    def __init__(self, repository) -> None:
        self._repository = repository
        self.attempt_reads = 0
        self.outcome_reads = 0
        self.history_reads = 0

    def get_spawn_provider_attempt(self, provider_idempotency_key: str):
        self.attempt_reads += 1
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id: str):
        self.outcome_reads += 1
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )

    def list_spawn_provider_reconciliations(self, authorization_id: str):
        self.history_reads += 1
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _V3_06JCountingTerminalInventorySource:
    """Count only C4C1's four existing strict reads, in order."""

    __slots__ = ("_repository", "calls")

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls = []

    def get(self, occurrence_id):
        self.calls.append("occurrence")
        return self._repository.get(occurrence_id)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        return self._repository.get_spawn_provider_outcome(authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _V3_06KCountingSpawnCompletionSource:
    """Count the C4C2 port calls: eight reads and one append on success.

    Implements the frozen ``SidecarSpawnCompletionPort`` protocol over
    exactly the real strict ``DailyReviewSidecarRepository`` port of
    the one isolated store the test-owned request names: the strict
    occurrence read, the three strict c4b2/c4b3a reads the unchanged
    c4b3b verifier consumes for each of two canonical units, the final
    occurrence read, and the one transactional
    ``append_checkpoint`` write are all REAL durable repository
    operations delegated unchanged, each counted in one in-memory
    list/integer so the 06K boundary proves the real completion
    service performed exactly its bounded strict-read/append sequence
    — and, on the rejected row, zero calls of any kind — through the
    existing repository writer alone. There is no second store, no
    provider port, no clock, and no synthetic input anywhere in this
    class: it is test fixture wiring around real durable reads and the
    one existing repository writer, never a production source and
    never a new persistence authority, and it is never serialized,
    returned, or rendered outside the one task process that constructs
    it.
    """

    __slots__ = ("_repository", "append_calls", "calls")

    def __init__(self, repository) -> None:
        self._repository = repository
        self.append_calls = 0
        self.calls = []

    def get(self, occurrence_id):
        self.calls.append("occurrence")
        return self._repository.get(occurrence_id)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )

    def append_checkpoint(self, command):
        self.append_calls += 1
        return self._repository.append_checkpoint(command)


def _v3_06i_readonly_snapshot(
    repository,
    occurrence_id,
    unit_id,
    provider_idempotency_key,
    authorization_id,
):
    """One strict read-only durable snapshot of the complete V3-06I
    terminal-proof scene.

    The exact read set every V3-06I verifier call is bracketed with:
    the occurrence's complete checkpoint prefix (the unchanged
    prefix-3 chain), the parent DomainJob with its lease facts, the
    committed prepare manifest, the unchanged durable REQUESTED
    spawn-attempt record of the selected unit, the deterministic
    semantic continuation projection derived from the strictly read
    occurrence, and the complete provider
    authorization/outcome/reconciliation-history rows. Every element
    is one existing strict repository read or one existing pure
    projection over its result — no write, append, provider call, or
    second store exists anywhere in this helper — and every element
    is one immutable value-comparable record, so equality of two
    snapshots proves the bracketed call mutated nothing.
    """

    from trader.jobs import project_daily_review_sidecar_continuation

    occurrence = repository.get(occurrence_id)
    if occurrence is None:
        raise ValueError(
            "the V3-06I read-only snapshot found no registered "
            "occurrence; the application port fails closed"
        ) from None
    return (
        occurrence.checkpoints,
        occurrence.parent_job,
        repository.get_prepare_manifest(occurrence_id),
        repository.get_spawn_attempt(occurrence_id, unit_id),
        project_daily_review_sidecar_continuation(occurrence),
        repository.get_spawn_provider_attempt(provider_idempotency_key),
        repository.get_spawn_provider_outcome(authorization_id),
        repository.list_spawn_provider_reconciliations(authorization_id),
    )


def _spawn_provider_outcome_once(request: dict) -> tuple:
    """The one proof-gated SPAWN provider-outcome boundary (06G).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Inside the one open store, while
    the task is running and before the store closes, the complete
    genuine prefix-3 → C4B1 ``REQUESTED`` chain the 06F success row
    runs executes first with no Prefect serialization anywhere
    between its steps — the real c3b verifier mints the genuine proof
    over the same narrow read-only source, the real c3c
    ``complete_prepare`` makes exactly one genuine sequence-2 write,
    the strict baseline re-read observes the legal sequence-2 prefix,
    the exact original in-memory completion object goes to the real
    c4a ``issue_spawn_intent``, the strict prefix-3 re-read observes
    the committed sequence-3 row, and the exact original C4A result
    object goes straight to the real c4b1
    ``request_spawn_attempt`` — and then the boundary strictly reads
    back the exact durable ``REQUESTED`` record as the prefix-3
    baseline, failing closed unless the strict ``get_spawn_attempt``
    read equals the exact record the C4B1 call returned. That exact
    durable record then goes straight into the existing real C4B2
    executor — the frozen ``ExecuteSidecarSpawnAttempt`` built only
    from the durable record, the request's attempt count, the
    request's parsed leased instant as the one dispatch time, and the
    request's claim token, executed twice over the same open store's
    real repository port with the one pure in-memory fixed-response
    stub provider. The first execution holds the fresh pre-call
    authorization and therefore invokes the stub exactly once; the
    executor alone appends exactly one immutable ``ACCEPTED`` outcome
    fact from the one fixed synthetic evidence. The second execution
    is the exact replay — the identical frozen
    ``ExecuteSidecarSpawnAttempt`` object passed to the executor
    again, never a second construction — and must return the same
    durable outcome with the stub invoked exactly once still and no
    second authorization or outcome added; the boundary fails closed
    on every drift. The additive V3-06I terminal-proof step then
    strictly reads back the exact durable c4b2 authorization/outcome
    pair and performs exactly one existing read-only
    ``SidecarSpawnEffectVerifier.verify_spawn_effect`` call over one
    ``VerifySidecarSpawnEffectRequest`` built from exactly that
    strict pair, through the one narrow counting read source whose
    three reads are each performed exactly once; the minted proof
    must be exactly the terminal original accepted proof of this
    durable scene, one strict read-only snapshot of the complete
    scene taken before and after the call must compare equal, and
    the stub's invocation counter must stay exactly one. The minted
    proof, its private verifier capability, the completion request,
    the original completion object and its one-object capability, the
    C4A request and result objects, the C4B1 request value, the exact
    C4B1 record, the one ``ExecuteSidecarSpawnAttempt`` value, the
    executor's private command and grant capabilities, the stub
    provider, the typed evidence, the full outcome records, the
    verification request, and the minted terminal proof are
    never serialized, copied, reconstructed, or returned. The existing
    06G/06H modes return their frozen safe tuples; V3-06J returns only
    a fixed six-string summary (classification, inventory ID, and the
    two unit/authorization ID pairs), never a proof, capability, or
    full record; V3-06K returns only a fixed four-string summary (the
    C4C2 disposition value, the committed sequence-4 checkpoint id and
    semantic fingerprint or the two fixed absent literals for the
    zero-write rejected-units blocker, and the gated inventory id);
    V3-06L returns only a fixed seven-string summary (those same four
    fields plus the fixed projection classification and the two
    derived spec ids — the two fixed absent literals on the blocked
    row), never a proof, capability, specification value, or full
    record; V3-06N returns only a fixed six-field summary (those same
    four fields plus the one fixed publication classification and the
    preselected fixed integer ordinal), never a path, root identity,
    ref, digest, payload byte, durable record, handle, publication
    id, or opaque request object. The store handle is closed on every
    path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_completion import (
        CompleteSidecarPrepareRequest,
        SidecarPrepareCompletionService,
    )
    from trader.application.sidecar_prepare_effect_proof import (
        SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        SidecarPrepareEffectVerifier,
        SidecarPrepareEffectVerifierIdentity,
        VerifySidecarPrepareEffectRequest,
    )
    from trader.application.sidecar_spawn_attempt_request import (
        RequestSidecarSpawnAttempt,
        SidecarSpawnAttemptRequestService,
    )
    from trader.application.sidecar_spawn_completion import (
        CompleteSidecarSpawnRequest,
        SidecarSpawnCompletionDisposition,
        SidecarSpawnCompletionService,
    )
    from trader.application.sidecar_spawn_effect_proof import (
        SidecarSpawnEffectDisposition,
        SidecarSpawnEffectProofSource,
        SidecarSpawnEffectVerifier,
        VerifySidecarSpawnEffectRequest,
    )
    from trader.application.sidecar_spawn_intent import (
        IssueSidecarSpawnIntentRequest,
        SidecarSpawnIntentIssuanceService,
    )
    from trader.application.sidecar_spawn_provider_outcome import (
        ExecuteSidecarSpawnAttempt,
        SidecarSpawnProviderExecutor,
    )
    from trader.application.sidecar_spawn_terminal_inventory import (
        SidecarSpawnTerminalInventoryClassification,
        SidecarSpawnTerminalInventoryVerifier,
        VerifySidecarSpawnTerminalInventoryRequest,
    )
    from trader.persistence.sidecar_spawn_provider_outcome import (
        SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    )
    from trader.persistence.store import CandidateStore

    occurred_at = _parse_request_utc(request["occurred_at"])
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06G typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            raise ValueError(
                "the V3-06G typed-port request names an occurrence "
                "without the exact sequence-1 prepare intent prefix; "
                "the application port fails closed"
            ) from None
        intent = checkpoints[0]
        record = repository.get_prepare_manifest(request["occurrence_id"])
        if record is None:
            raise ValueError(
                "the V3-06G typed-port request names an occurrence with "
                "no committed prepare manifest; the application port "
                "fails closed"
            ) from None
        # The genuine c3b verifier, exactly as in 06C/06D/06E/06F: one
        # real verifier construction over the same narrow 06C proof
        # source, one verify call whose every field is an expectation
        # copied from the durable reads above. The minted proof exists
        # only in this task's memory from here on.
        proof = SidecarPrepareEffectVerifier(
            _V3_06CIsolatedPrepareEffectProofSource(
                repository, request["occurrence_id"]
            )
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=(
                    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
                occurrence_id=occurrence.occurrence_id,
                parent_job_identity=occurrence.parent_job.identity,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
                phase=intent.phase,
                intent_idempotency_key=intent.idempotency_key,
                operation_key=intent.operation_key,
                evidence=intent.evidence,
                expected_manifest_id=record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    record.manifest.manifest_fingerprint
                ),
            )
        )
        # The exact in-memory proof plus the ownership/time capability,
        # straight to the existing real c3c service over the same open
        # store's strict repository port — exactly one call, the
        # genuine prerequisite sequence-2 PREPARE COMPLETED write. The
        # returned completion object is the one original object.
        completion = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        completion_record = completion.checkpoint
        if completion_record is None:
            raise ValueError(
                "the V3-06G typed-port prerequisite prepare completion "
                "made no committed sequence-2 write; the application "
                "port fails closed"
            ) from None
        baseline = repository.get(request["occurrence_id"])
        if baseline is None:
            raise ValueError(
                "the V3-06G typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline_checkpoints = baseline.checkpoints
        if (
            len(baseline_checkpoints) != 2
            or baseline_checkpoints[1].sequence != 2
            or baseline_checkpoints[1].phase != "prepare"
            or baseline_checkpoints[1].kind != "completed"
            or baseline_checkpoints[1].occurrence_id
            != request["occurrence_id"]
            or baseline_checkpoints[1].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline_checkpoints[1].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline_checkpoints[1].occurred_at != occurred_at
            or baseline_checkpoints[1].checkpoint_id
            != completion_record.checkpoint_id
            or baseline_checkpoints[1].semantic_fingerprint
            != completion_record.semantic_fingerprint
            or baseline_checkpoints[1].predecessor_checkpoint_id
            != intent.checkpoint_id
            or baseline_checkpoints[1].predecessor_fingerprint
            != intent.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06G typed-port observed durable state without "
                "the exact legal sequence-2 completion baseline; the "
                "application port fails closed"
            ) from None
        # The exact ORIGINAL completion object — no serialization,
        # copy, or reconstruction — straight to the existing real c4a
        # service over the same open store's strict repository port,
        # keeping the request's valid leased instant: the genuine
        # committed sequence-3 baseline is this boundary's
        # prerequisite.
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(
            IssueSidecarSpawnIntentRequest(
                prepare_completion=completion,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        spawn_record = result.checkpoint
        if spawn_record is None:
            raise ValueError(
                "the V3-06G typed-port prerequisite spawn intent made "
                "no committed sequence-3 write; the application port "
                "fails closed"
            ) from None
        # The strict prefix-3 baseline observation, exactly as in 06F:
        # one further strict repository read must observe the resulting
        # legal sequence-3 checkpoint as the current durable prefix and
        # the committed manifest must still equal the manifest record
        # read before completion; never trusting the in-memory C4A
        # result object alone.
        baseline3 = repository.get(request["occurrence_id"])
        if baseline3 is None:
            raise ValueError(
                "the V3-06G typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline3_checkpoints = baseline3.checkpoints
        if (
            len(baseline3_checkpoints) != 3
            or baseline3_checkpoints[2].sequence != 3
            or baseline3_checkpoints[2].phase != "spawn"
            or baseline3_checkpoints[2].kind != "intent"
            or baseline3_checkpoints[2].occurrence_id
            != request["occurrence_id"]
            or baseline3_checkpoints[2].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline3_checkpoints[2].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline3_checkpoints[2].occurred_at != occurred_at
            or baseline3_checkpoints[2].checkpoint_id
            != spawn_record.checkpoint_id
            or baseline3_checkpoints[2].semantic_fingerprint
            != spawn_record.semantic_fingerprint
            or baseline3_checkpoints[2].predecessor_checkpoint_id
            != completion_record.checkpoint_id
            or baseline3_checkpoints[2].predecessor_fingerprint
            != completion_record.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06G typed-port observed durable state without "
                "the exact legal sequence-3 spawn-intent baseline; the "
                "application port fails closed"
            ) from None
        baseline3_manifest = repository.get_prepare_manifest(
            request["occurrence_id"]
        )
        if (
            baseline3_manifest is None
            or baseline3_manifest.manifest.manifest_id
            != record.manifest.manifest_id
            or baseline3_manifest.manifest.manifest_fingerprint
            != record.manifest.manifest_fingerprint
        ):
            raise ValueError(
                "the V3-06G typed-port observed a post-spawn committed "
                "manifest differing from the manifest read before "
                "completion; the application port fails closed"
            ) from None
        # The exact ORIGINAL C4A result object — no serialization,
        # copy, or reconstruction — straight to the existing real c4b1
        # service over the same open store's strict repository port,
        # selecting the same fixed one-based unit of the descriptor's
        # two-unit inventory with the request's valid leased instant.
        attempt_record = SidecarSpawnAttemptRequestService(
            repository
        ).request_spawn_attempt(
            RequestSidecarSpawnAttempt(
                spawn_intent_result=result,
                unit_ordinal=_REQUEST_SPAWN_ATTEMPT_UNIT_ORDINAL,
                expected_attempt_count=request["expected_attempt_count"],
                requested_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        # The strict durable REQUESTED readback: the one strict
        # repository read over the selected unit must return exactly the
        # record the C4B1 call returned — the exact durable REQUESTED
        # record is the prefix-3 baseline the executor below consumes,
        # never the in-memory result object alone.
        durable_spawn_attempt = repository.get_spawn_attempt(
            request["occurrence_id"], attempt_record.request.unit_id
        )
        if (
            durable_spawn_attempt is None
            or durable_spawn_attempt != attempt_record
        ):
            raise ValueError(
                "the V3-06G typed-port strictly read back a "
                "spawn-attempt record that is not the exact durable "
                "REQUESTED record the request boundary returned; the "
                "application port fails closed"
            ) from None
        # The one frozen executor request, built only from the exact
        # durable record, the request's attempt count, the request's
        # parsed leased instant as the one dispatch time, and the
        # request's claim token — the identical object both executions
        # below pass to the executor, never a second construction.
        execute_request = ExecuteSidecarSpawnAttempt(
            spawn_attempt_record=durable_spawn_attempt,
            expected_attempt_count=request["expected_attempt_count"],
            dispatch_at=occurred_at,
            claim_token=request["claim_token"],
        )
        stub_provider = _V3_06GFixedResponseStubProvider()
        executor = SidecarSpawnProviderExecutor(repository, stub_provider)
        # The first execution: the fresh pre-call authorization grants
        # the one provider call, so the stub is invoked exactly once
        # and the executor alone appends exactly one immutable outcome
        # fact from the one fixed synthetic ACCEPTED evidence.
        first_outcome_record = executor.execute_one(execute_request)
        if stub_provider.spawn_calls != 1:
            raise ValueError(
                "the V3-06G fresh authorization did not invoke the one "
                "fixed-response provider stub exactly once; the "
                "application port fails closed"
            ) from None
        first_outcome = first_outcome_record.outcome
        if (
            first_outcome.state
            != SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
            or first_outcome.external_handle
            != _SPAWN_PROVIDER_OUTCOME_EXTERNAL_HANDLE
            or first_outcome.unknown_reason is not None
            or first_outcome.spawn_attempt_id
            != durable_spawn_attempt.request.attempt_id
            or first_outcome.unit_id
            != durable_spawn_attempt.request.unit_id
        ):
            raise ValueError(
                "the V3-06G durable provider outcome is not the one "
                "accepted outcome bound to the same REQUESTED attempt "
                "and unit; the application port fails closed"
            ) from None
        # The second execution: the exact replay — the identical frozen
        # execute_request object passed to execute_one again, never a
        # second construction — must return the same durable outcome
        # through the existing replay containment, adding no
        # authorization, no outcome, and no second provider call.
        replayed_outcome_record = executor.execute_one(execute_request)
        if stub_provider.spawn_calls != 1:
            raise ValueError(
                "the V3-06G exact replay invoked the fixed-response "
                "provider stub again; the application port fails closed"
            ) from None
        if replayed_outcome_record != first_outcome_record:
            raise ValueError(
                "the V3-06G exact replay did not return the same "
                "immutable durable provider outcome; the application "
                "port fails closed"
            ) from None
        # The additive V3-06I terminal-proof step: the settled terminal
        # effect proven read-only in this same task process. The two
        # strict repository reads must return exactly the durable c4b2
        # authorization and the exact immutable accepted outcome the two
        # executor executions observed — the durable pair the one
        # verification request below is built from, never the in-memory
        # executor return alone.
        durable_authorization = repository.get_spawn_provider_attempt(
            first_outcome.provider_idempotency_key
        )
        if durable_authorization is None:
            raise ValueError(
                "the V3-06G typed-port strictly read back no durable "
                "spawn-provider authorization for the accepted "
                "outcome; the application port fails closed"
            ) from None
        durable_outcome = repository.get_spawn_provider_outcome(
            durable_authorization.authorization.authorization_id
        )
        if durable_outcome is None or (
            durable_outcome != first_outcome_record
        ):
            raise ValueError(
                "the V3-06G typed-port strictly read back a provider "
                "outcome that is not the exact durable accepted "
                "outcome the executor appended; the application port "
                "fails closed"
            ) from None
        # The one read-only terminal verification over exactly that
        # strict durable pair, bracketed by value-equal strict
        # read-only snapshots and separately counted from the stub
        # provider's own counter above: the real verifier performs
        # exactly the three strict reads and mints the one terminal
        # original accepted proof of this durable scene.
        proof_source = _V3_06IIsolatedSpawnEffectProofSource(repository)
        snapshot_before = _v3_06i_readonly_snapshot(
            repository,
            request["occurrence_id"],
            durable_spawn_attempt.request.unit_id,
            first_outcome.provider_idempotency_key,
            first_outcome.authorization_id,
        )
        effect_proof = SidecarSpawnEffectVerifier(
            proof_source
        ).verify_spawn_effect(
            VerifySidecarSpawnEffectRequest(
                attempt_record=durable_authorization,
                outcome_record=durable_outcome,
            )
        )
        if (
            effect_proof.proof_source
            is not SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
            or effect_proof.effect_disposition
            is not SidecarSpawnEffectDisposition.ACCEPTED
        ):
            raise ValueError(
                "the V3-06I terminal spawn-effect proof is not the one "
                "terminal original accepted proof of this durable "
                "scene; the application port fails closed"
            ) from None
        if (
            proof_source.attempt_reads,
            proof_source.outcome_reads,
            proof_source.history_reads,
        ) != (1, 1, 1):
            raise ValueError(
                "the V3-06I terminal spawn-effect verification did not "
                "perform exactly the three strict reads; the "
                "application port fails closed"
            ) from None
        if (
            _v3_06i_readonly_snapshot(
                repository,
                request["occurrence_id"],
                durable_spawn_attempt.request.unit_id,
                first_outcome.provider_idempotency_key,
                first_outcome.authorization_id,
            )
            != snapshot_before
        ):
            raise ValueError(
                "the V3-06I terminal spawn-effect proof changed any "
                "strictly read durable fact; the application port "
                "fails closed"
            ) from None
        if stub_provider.spawn_calls != 1:
            raise ValueError(
                "the V3-06I terminal spawn-effect proof invoked the "
                "fixed-response provider stub; the application port "
                "fails closed"
            ) from None
        terminal_inventory_id = None
        terminal_inventory_unit_ids = None
        terminal_inventory_authorization_ids = None
        spawn_completion_disposition = None
        spawn_completion_checkpoint_id = None
        spawn_completion_fingerprint = None
        spawn_completion_inventory_id = None
        spawn_completion_projection_classification = None
        spawn_completion_first_spec_id = None
        spawn_completion_second_spec_id = None
        envelope_policy_classification = None
        envelope_policy_first_job_id = None
        envelope_policy_second_job_id = None
        envelope_policy_fingerprint = None
        input_publication_classification = None
        child_registration_observation = None
        if request["port_mode"] == PORT_MODE_SPAWN_TERMINAL_INVENTORY:
            # The first genuine ordinal-1 C4B3B proof above must not
            # satisfy C4C1 by count. The exact request constructor is
            # the real fail-closed boundary and must reject before its
            # read source can be touched.
            try:
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=(effect_proof,),
                )
            except ValueError as error:
                if str(error) != (
                    "the supplied proofs are not exactly one genuine "
                    "terminal proof per descriptor unit: missing, extra, "
                    "or duplicate units reject the whole inventory"
                ):
                    raise
            else:
                raise ValueError(
                    "the V3-06J C4C1 request accepted an incomplete "
                    "two-unit proof inventory"
                ) from None

            # Derive the second legal C4B1 request from the same exact
            # in-memory committed C4A result, selecting its one-based
            # ordinal-2 unit. Only the existing bounded C4B2 executor
            # and one hermetic fixed REJECTED response stub run here.
            second_attempt_record = SidecarSpawnAttemptRequestService(
                repository
            ).request_spawn_attempt(
                RequestSidecarSpawnAttempt(
                    spawn_intent_result=result,
                    unit_ordinal=2,
                    expected_attempt_count=request[
                        "expected_attempt_count"
                    ],
                    requested_at=occurred_at,
                    claim_token=request["claim_token"],
                )
            )
            durable_second_attempt = repository.get_spawn_attempt(
                request["occurrence_id"],
                second_attempt_record.request.unit_id,
            )
            if (
                durable_second_attempt is None
                or durable_second_attempt != second_attempt_record
                or durable_second_attempt.request.unit_ordinal != 2
                or durable_second_attempt.request.descriptor_id
                != result.descriptor.descriptor_id
            ):
                raise ValueError(
                    "the V3-06J second C4B1 request is not the exact "
                    "durable ordinal-2 record of the same C4A descriptor"
                ) from None
            second_execute_request = ExecuteSidecarSpawnAttempt(
                spawn_attempt_record=durable_second_attempt,
                expected_attempt_count=request["expected_attempt_count"],
                dispatch_at=occurred_at,
                claim_token=request["claim_token"],
            )
            rejected_stub = _V3_06JFixedRejectedResponseStubProvider()
            second_executor = SidecarSpawnProviderExecutor(
                repository, rejected_stub
            )
            second_outcome_record = second_executor.execute_one(
                second_execute_request
            )
            if rejected_stub.spawn_calls != 1:
                raise ValueError(
                    "the V3-06J ordinal-2 C4B2 authorization did not "
                    "invoke exactly one fixed response"
                ) from None
            second_outcome = second_outcome_record.outcome
            if (
                second_outcome.state != "rejected"
                or second_outcome.external_handle is not None
                or second_outcome.unknown_reason is not None
                or second_outcome.spawn_attempt_id
                != durable_second_attempt.request.attempt_id
                or second_outcome.unit_id
                != durable_second_attempt.request.unit_id
            ):
                raise ValueError(
                    "the V3-06J ordinal-2 outcome is not the exact "
                    "rejected no-handle result"
                ) from None
            second_authorization = repository.get_spawn_provider_attempt(
                second_outcome.provider_idempotency_key
            )
            if second_authorization is None:
                raise ValueError(
                    "the V3-06J ordinal-2 authorization is absent"
                ) from None
            durable_second_outcome = repository.get_spawn_provider_outcome(
                second_authorization.authorization.authorization_id
            )
            if durable_second_outcome != second_outcome_record:
                raise ValueError(
                    "the V3-06J ordinal-2 terminal outcome differs from "
                    "its strict durable read"
                ) from None
            second_proof_source = _V3_06IIsolatedSpawnEffectProofSource(
                repository
            )
            second_effect_proof = SidecarSpawnEffectVerifier(
                second_proof_source
            ).verify_spawn_effect(
                VerifySidecarSpawnEffectRequest(
                    attempt_record=second_authorization,
                    outcome_record=durable_second_outcome,
                )
            )
            if (
                second_effect_proof.proof_source
                is not SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
                or second_effect_proof.effect_disposition
                is not SidecarSpawnEffectDisposition.REJECTED
                or (
                    second_proof_source.attempt_reads,
                    second_proof_source.outcome_reads,
                    second_proof_source.history_reads,
                )
                != (1, 1, 1)
                or rejected_stub.spawn_calls != 1
            ):
                raise ValueError(
                    "the V3-06J ordinal-2 terminal proof is not the "
                    "one bounded original rejected proof"
                ) from None

            # C4C1 itself receives the exact same original C4A result
            # and both genuine proofs. Its narrow source exposes only
            # its four existing strict reads and no mutation surface.
            inventory_source = _V3_06JCountingTerminalInventorySource(
                repository
            )
            inventory_verifier = SidecarSpawnTerminalInventoryVerifier(
                inventory_source
            )
            try:
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=(effect_proof,),
                )
            except ValueError as error:
                if str(error) != (
                    "the supplied proofs are not exactly one genuine "
                    "terminal proof per descriptor unit: missing, extra, "
                    "or duplicate units reject the whole inventory"
                ):
                    raise
            else:
                raise ValueError(
                    "the V3-06J incomplete one-proof inventory was not "
                    "rejected before reads"
                ) from None
            if inventory_source.calls:
                raise ValueError(
                    "the V3-06J incomplete inventory performed a read"
                ) from None
            inventory_before = (
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_spawn_attempt.request.unit_id,
                    first_outcome.provider_idempotency_key,
                    first_outcome.authorization_id,
                ),
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_second_attempt.request.unit_id,
                    second_outcome.provider_idempotency_key,
                    second_outcome.authorization_id,
                ),
            )
            inventory = inventory_verifier.verify_spawn_terminal_inventory(
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=(effect_proof, second_effect_proof),
                )
            )
            expected_inventory_reads = [
                "occurrence",
                "attempt",
                "outcome",
                "history",
                "attempt",
                "outcome",
                "history",
            ]
            if inventory_source.calls != expected_inventory_reads:
                raise ValueError(
                    "the V3-06J C4C1 verifier exceeded its exact "
                    "bounded strict-read sequence"
                ) from None
            if (
                inventory.classification.value != "rejected_units"
                or inventory.spawn_intent_result is not result
                or len(inventory.proofs) != 2
                or inventory.proofs[0] != effect_proof
                or inventory.proofs[1] != second_effect_proof
                or inventory.proofs[0].effect_disposition
                is not SidecarSpawnEffectDisposition.ACCEPTED
                or inventory.proofs[1].effect_disposition
                is not SidecarSpawnEffectDisposition.REJECTED
                or inventory.proofs[0].outcome_record.outcome.external_handle
                != _SPAWN_PROVIDER_OUTCOME_EXTERNAL_HANDLE
                or inventory.proofs[1].outcome_record.outcome.external_handle
                is not None
            ):
                raise ValueError(
                    "the V3-06J C4C1 inventory did not preserve the "
                    "exact mixed unit-to-proof mapping"
                ) from None
            inventory_after = (
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_spawn_attempt.request.unit_id,
                    first_outcome.provider_idempotency_key,
                    first_outcome.authorization_id,
                ),
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_second_attempt.request.unit_id,
                    second_outcome.provider_idempotency_key,
                    second_outcome.authorization_id,
                ),
            )
            if inventory_after != inventory_before:
                raise ValueError(
                    "the V3-06J C4C1 verification changed a durable "
                    "terminal fact"
                ) from None
            if stub_provider.spawn_calls != 1 or rejected_stub.spawn_calls != 1:
                raise ValueError(
                    "the V3-06J read-only proof stage made an additional "
                    "provider call"
                ) from None
            terminal_inventory_id = inventory.inventory_id
            terminal_inventory_unit_ids = (
                durable_spawn_attempt.request.unit_id,
                durable_second_attempt.request.unit_id,
            )
            terminal_inventory_authorization_ids = (
                durable_authorization.authorization.authorization_id,
                second_authorization.authorization.authorization_id,
            )
        if request["port_mode"] in (
            PORT_MODE_SPAWN_COMPLETION,
            PORT_MODE_SPAWN_COMPLETION_REJECTED,
            PORT_MODE_SPAWN_COMPLETION_PROJECTION,
            PORT_MODE_SPAWN_COMPLETION_PROJECTION_REJECTED,
            PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY,
            PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED,
            PORT_MODE_SPAWN_COMPLETION_INPUT_PUBLICATION,
            PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION,
        ):
            # The two additive V3-06L projection rows reuse this exact
            # V3-06K chain unchanged — the same second C4B1 request,
            # bounded C4B2 authorization over the same hermetic
            # fixed-response stubs, second V3-06I terminal proof,
            # complete C4C1 inventory, one genuine C4C2 invocation,
            # and (on the accepted row) its exact same-request replay —
            # before the additive pure projection step below; the one
            # additive V3-06N publication row reuses the same accepted
            # chain unchanged before its publication step below.
            accepted_completion_mode = request["port_mode"] in (
                PORT_MODE_SPAWN_COMPLETION,
                PORT_MODE_SPAWN_COMPLETION_PROJECTION,
                PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY,
                PORT_MODE_SPAWN_COMPLETION_INPUT_PUBLICATION,
                PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION,
            )
            # The additive V3-06K completion rows: derive the second
            # legal C4B1 request from the same exact in-memory
            # committed C4A result (its one-based ordinal-2 unit),
            # execute exactly one bounded C4B2 authorization over one
            # further hermetic fixed-response in-memory stub — the
            # accepted row's stub echoing the one fixed DISTINCT second
            # synthetic external handle, the rejected row's reusing the
            # exact fixed REJECTED/no-handle response the 06J inventory
            # row uses — mint the second genuine V3-06I terminal proof,
            # and verify the complete two-unit C4C1 inventory exactly
            # as the 06J row does, all before the one genuine C4C2
            # invocation below. Only the existing bounded C4B2 executor
            # and the pure in-memory stubs run here.
            second_attempt_record = SidecarSpawnAttemptRequestService(
                repository
            ).request_spawn_attempt(
                RequestSidecarSpawnAttempt(
                    spawn_intent_result=result,
                    unit_ordinal=2,
                    expected_attempt_count=request[
                        "expected_attempt_count"
                    ],
                    requested_at=occurred_at,
                    claim_token=request["claim_token"],
                )
            )
            durable_second_attempt = repository.get_spawn_attempt(
                request["occurrence_id"],
                second_attempt_record.request.unit_id,
            )
            if (
                durable_second_attempt is None
                or durable_second_attempt != second_attempt_record
                or durable_second_attempt.request.unit_ordinal != 2
                or durable_second_attempt.request.descriptor_id
                != result.descriptor.descriptor_id
            ):
                raise ValueError(
                    "the V3-06K second C4B1 request is not the exact "
                    "durable ordinal-2 record of the same C4A descriptor"
                ) from None
            second_execute_request = ExecuteSidecarSpawnAttempt(
                spawn_attempt_record=durable_second_attempt,
                expected_attempt_count=request["expected_attempt_count"],
                dispatch_at=occurred_at,
                claim_token=request["claim_token"],
            )
            expected_second_state = (
                SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
                if accepted_completion_mode
                else "rejected"
            )
            expected_second_handle = (
                _SPAWN_COMPLETION_SECOND_EXTERNAL_HANDLE
                if accepted_completion_mode
                else None
            )
            expected_second_disposition = (
                SidecarSpawnEffectDisposition.ACCEPTED
                if accepted_completion_mode
                else SidecarSpawnEffectDisposition.REJECTED
            )
            expected_classification = (
                SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
                if accepted_completion_mode
                else SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
            )
            expected_completion_disposition = (
                SidecarSpawnCompletionDisposition.COMMITTED
                if accepted_completion_mode
                else SidecarSpawnCompletionDisposition.REJECTED_UNITS_BLOCKED
            )
            second_stub = (
                _V3_06KFixedAcceptedResponseStubProvider()
                if accepted_completion_mode
                else _V3_06JFixedRejectedResponseStubProvider()
            )
            second_executor = SidecarSpawnProviderExecutor(
                repository, second_stub
            )
            second_outcome_record = second_executor.execute_one(
                second_execute_request
            )
            if second_stub.spawn_calls != 1:
                raise ValueError(
                    "the V3-06K ordinal-2 C4B2 authorization did not "
                    "invoke exactly one fixed response"
                ) from None
            second_outcome = second_outcome_record.outcome
            if (
                second_outcome.state != expected_second_state
                or second_outcome.external_handle != expected_second_handle
                or second_outcome.unknown_reason is not None
                or second_outcome.spawn_attempt_id
                != durable_second_attempt.request.attempt_id
                or second_outcome.unit_id
                != durable_second_attempt.request.unit_id
            ):
                raise ValueError(
                    "the V3-06K ordinal-2 outcome is not the exact "
                    "expected fixed-response result"
                ) from None
            second_authorization = repository.get_spawn_provider_attempt(
                second_outcome.provider_idempotency_key
            )
            if second_authorization is None:
                raise ValueError(
                    "the V3-06K ordinal-2 authorization is absent"
                ) from None
            durable_second_outcome = repository.get_spawn_provider_outcome(
                second_authorization.authorization.authorization_id
            )
            if durable_second_outcome != second_outcome_record:
                raise ValueError(
                    "the V3-06K ordinal-2 terminal outcome differs from "
                    "its strict durable read"
                ) from None
            second_proof_source = _V3_06IIsolatedSpawnEffectProofSource(
                repository
            )
            second_effect_proof = SidecarSpawnEffectVerifier(
                second_proof_source
            ).verify_spawn_effect(
                VerifySidecarSpawnEffectRequest(
                    attempt_record=second_authorization,
                    outcome_record=durable_second_outcome,
                )
            )
            if (
                second_effect_proof.proof_source
                is not SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
                or second_effect_proof.effect_disposition
                is not expected_second_disposition
                or (
                    second_proof_source.attempt_reads,
                    second_proof_source.outcome_reads,
                    second_proof_source.history_reads,
                )
                != (1, 1, 1)
                or second_stub.spawn_calls != 1
            ):
                raise ValueError(
                    "the V3-06K ordinal-2 terminal proof is not the "
                    "one bounded original proof of its fixed response"
                ) from None
            # C4C1 itself receives the exact same original C4A result
            # and both genuine proofs; its narrow counting source
            # exposes only its four existing strict reads.
            inventory_source = _V3_06JCountingTerminalInventorySource(
                repository
            )
            inventory_verifier = SidecarSpawnTerminalInventoryVerifier(
                inventory_source
            )
            inventory_before = (
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_spawn_attempt.request.unit_id,
                    first_outcome.provider_idempotency_key,
                    first_outcome.authorization_id,
                ),
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_second_attempt.request.unit_id,
                    second_outcome.provider_idempotency_key,
                    second_outcome.authorization_id,
                ),
            )
            inventory = inventory_verifier.verify_spawn_terminal_inventory(
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=(effect_proof, second_effect_proof),
                )
            )
            expected_inventory_reads = [
                "occurrence",
                "attempt",
                "outcome",
                "history",
                "attempt",
                "outcome",
                "history",
            ]
            if inventory_source.calls != expected_inventory_reads:
                raise ValueError(
                    "the V3-06K C4C1 verifier exceeded its exact "
                    "bounded strict-read sequence"
                ) from None
            if (
                inventory.classification is not expected_classification
                or inventory.spawn_intent_result is not result
                or len(inventory.proofs) != 2
                or inventory.proofs[0] != effect_proof
                or inventory.proofs[1] != second_effect_proof
                or inventory.proofs[0].effect_disposition
                is not SidecarSpawnEffectDisposition.ACCEPTED
                or inventory.proofs[1].effect_disposition
                is not expected_second_disposition
                or inventory.proofs[0].outcome_record.outcome.external_handle
                != _SPAWN_PROVIDER_OUTCOME_EXTERNAL_HANDLE
                or inventory.proofs[1].outcome_record.outcome.external_handle
                != expected_second_handle
            ):
                raise ValueError(
                    "the V3-06K C4C1 inventory did not preserve the "
                    "exact unit-to-proof mapping"
                ) from None
            inventory_after = (
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_spawn_attempt.request.unit_id,
                    first_outcome.provider_idempotency_key,
                    first_outcome.authorization_id,
                ),
                _v3_06i_readonly_snapshot(
                    repository,
                    request["occurrence_id"],
                    durable_second_attempt.request.unit_id,
                    second_outcome.provider_idempotency_key,
                    second_outcome.authorization_id,
                ),
            )
            if inventory_after != inventory_before:
                raise ValueError(
                    "the V3-06K C4C1 verification changed a durable "
                    "terminal fact"
                ) from None
            if stub_provider.spawn_calls != 1 or second_stub.spawn_calls != 1:
                raise ValueError(
                    "the V3-06K read-only proof stage made an additional "
                    "provider call"
                ) from None
            # The one genuine C4C2 invocation: the exact ORIGINAL
            # inventory value plus the caller's current ownership/time
            # capability — the real parent job's attempt count, the
            # request's valid leased instant, and the request's claim
            # token — through one narrow counting port whose every call
            # delegates to the real repository writer unchanged.
            completion_source = _V3_06KCountingSpawnCompletionSource(
                repository
            )
            completion_request = CompleteSidecarSpawnRequest(
                inventory=inventory,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
            completion_result = SidecarSpawnCompletionService(
                completion_source
            ).complete_spawn(completion_request)
            if accepted_completion_mode:
                completion_record = completion_result.checkpoint
                if (
                    completion_result.disposition
                    is not expected_completion_disposition
                    or completion_record is None
                    or completion_result.inventory is not inventory
                    or completion_result.occurrence_id
                    != request["occurrence_id"]
                    or completion_record.sequence != 4
                    or completion_record.phase != "spawn"
                    or completion_record.kind != "completed"
                    or completion_record.occurrence_id
                    != request["occurrence_id"]
                    or completion_record.parent_job_id
                    != occurrence.parent_job.identity.job_id
                    or completion_record.predecessor_checkpoint_id
                    != spawn_record.checkpoint_id
                    or completion_record.predecessor_fingerprint
                    != spawn_record.semantic_fingerprint
                    or completion_record.operation_key
                    != spawn_record.operation_key
                    or completion_record.authorized_attempt_count
                    != request["expected_attempt_count"]
                    or completion_record.occurred_at != occurred_at
                ):
                    raise ValueError(
                        "the V3-06K spawn completion is not the one "
                        "committed sequence-4 record of this "
                        "inventory's occurrence"
                    ) from None
                expected_completion_reads = [
                    "occurrence",
                    "attempt",
                    "outcome",
                    "history",
                    "attempt",
                    "outcome",
                    "history",
                    "occurrence",
                ]
                if (
                    completion_source.calls != expected_completion_reads
                    or completion_source.append_calls != 1
                ):
                    raise ValueError(
                        "the V3-06K completion service exceeded its "
                        "exact bounded port sequence"
                    ) from None
                # The independent in-task strict readback: one fresh
                # strict repository read must observe exactly the
                # four-row prefix whose complete sequence-4 record
                # equals the committed result's record — recorded
                # metadata included — under the current deterministic
                # projection of that prefix.
                completion_readback = repository.get(
                    request["occurrence_id"]
                )
                if completion_readback is None:
                    raise ValueError(
                        "the V3-06K completion readback is absent"
                    ) from None
                if (
                    len(completion_readback.checkpoints) != 4
                    or completion_readback.checkpoints[3] != completion_record
                ):
                    raise ValueError(
                        "the V3-06K strict readback did not observe "
                        "exactly the one committed sequence-4 record"
                    ) from None
                from trader.jobs import (
                    project_daily_review_sidecar_continuation,
                )

                completion_projection = (
                    project_daily_review_sidecar_continuation(
                        completion_readback
                    )
                )
                if (
                    completion_projection.progress != "spawn_completed"
                    or completion_projection.action
                    != "append_exact_next_phase_intent"
                    or completion_projection.phase != "collect"
                    or completion_projection.operational_prerequisite
                    != "none"
                    or completion_projection.checkpoint_count != 4
                ):
                    raise ValueError(
                        "the V3-06K current projection is not the "
                        "deterministic prefix-4 cell"
                    ) from None
                # The exact prefix-4 replay the frozen C4C2 contract
                # specifies: the identical request value — the same
                # original inventory object, attempt count, leased
                # instant, and claim token — through one further
                # counting port. The service re-proves the durable
                # evidence and confirms the current head while
                # authorizing no second append, no provider call, and
                # no new durable row of any kind.
                replay_source = _V3_06KCountingSpawnCompletionSource(
                    repository
                )
                replay_result = SidecarSpawnCompletionService(
                    replay_source
                ).complete_spawn(completion_request)
                if (
                    replay_result.disposition
                    is not expected_completion_disposition
                    or replay_result.inventory is not inventory
                    or replay_result.occurrence_id
                    != request["occurrence_id"]
                    or replay_result.checkpoint != completion_record
                ):
                    raise ValueError(
                        "the V3-06K exact replay did not return the "
                        "same committed completion"
                    ) from None
                if (
                    replay_source.calls != expected_completion_reads
                    or replay_source.append_calls != 0
                ):
                    raise ValueError(
                        "the V3-06K exact replay exceeded its bounded "
                        "read-only port sequence"
                    ) from None
                replay_readback = repository.get(request["occurrence_id"])
                if (
                    replay_readback is None
                    or len(replay_readback.checkpoints) != 4
                    or replay_readback.checkpoints[3] != completion_record
                ):
                    raise ValueError(
                        "the V3-06K exact replay added or changed any "
                        "durable record"
                    ) from None
                if (
                    stub_provider.spawn_calls != 1
                    or second_stub.spawn_calls != 1
                ):
                    raise ValueError(
                        "the V3-06K exact replay performed a provider "
                        "call"
                    ) from None
                spawn_completion_disposition = (
                    completion_result.disposition.value
                )
                spawn_completion_checkpoint_id = (
                    completion_record.checkpoint_id
                )
                spawn_completion_fingerprint = (
                    completion_record.semantic_fingerprint
                )
            else:
                # The closed zero-write rejected-units blocker: the
                # unchanged real C4C2 policy alone decides before any
                # port IO, so the counting port must show no read and
                # no append of any completion record, while the
                # durable prefix-3 chain, the parent job/attempt/lease
                # facts, and the accepted unit's durable outcome and
                # handle stay exactly as committed. The rejected path
                # is never a success and never makes the descriptor
                # effect-free.
                if (
                    completion_result.disposition
                    is not expected_completion_disposition
                    or completion_result.checkpoint is not None
                    or completion_result.inventory is not inventory
                    or completion_result.occurrence_id
                    != request["occurrence_id"]
                ):
                    raise ValueError(
                        "the V3-06K rejected-units completion is not "
                        "the closed zero-write blocker over the "
                        "original mixed inventory"
                    ) from None
                if completion_source.calls or completion_source.append_calls:
                    raise ValueError(
                        "the V3-06K rejected-units completion performed "
                        "port IO"
                    ) from None
                blocked_readback = repository.get(request["occurrence_id"])
                if (
                    blocked_readback is None
                    or len(blocked_readback.checkpoints) != 3
                    or blocked_readback.parent_job != occurrence.parent_job
                    or blocked_readback.parent_job_fingerprint
                    != occurrence.parent_job_fingerprint
                ):
                    raise ValueError(
                        "the V3-06K rejected-units completion changed "
                        "the prefix-3 chain or the parent "
                        "job/attempt/lease facts"
                    ) from None
                blocked_accepted_outcome = (
                    repository.get_spawn_provider_outcome(
                        durable_authorization.authorization.authorization_id
                    )
                )
                if blocked_accepted_outcome != first_outcome_record:
                    raise ValueError(
                        "the V3-06K rejected-units completion changed "
                        "the accepted unit's durable outcome"
                    ) from None
                if (
                    stub_provider.spawn_calls != 1
                    or second_stub.spawn_calls != 1
                ):
                    raise ValueError(
                        "the V3-06K rejected-units completion performed "
                        "a provider call"
                    ) from None
                spawn_completion_disposition = (
                    completion_result.disposition.value
                )
            spawn_completion_inventory_id = inventory.inventory_id
            if (
                request["port_mode"]
                in (
                    PORT_MODE_SPAWN_COMPLETION_INPUT_PUBLICATION,
                    PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION,
                )
            ):
                # The additive V3-06N publication step: the exact same
                # in-process genuine current-parent-fenced sequence-4
                # COMMITTED result and its exact same-request C4C2
                # replay above feed the unchanged real d4b2b2b
                # publication boundary over one fixture-fresh private
                # POSIX root initialized beneath the temporary scenario
                # root that holds the isolated V3 store. Exactly one
                # fixed preselected ordinal is published — once as the
                # fresh publication and once as the identical-request
                # replay — and every full content value, intent and
                # commit record, identity, digest, ref, path, and the
                # root itself stay inside this task process: the only
                # values that ever cross the Prefect result boundary
                # are the 06K four-field summary, the one fixed
                # publication classification, and the preselected
                # ordinal. The d4-family imports stay branch-local so
                # only this mode loads the publication dependency.
                import hashlib
                import json
                import stat

                from trader.application.sidecar_child_binding_evidence import (
                    encode_sidecar_child_binding_source_payload,
                )
                from trader.application.sidecar_child_envelope_policy import (
                    SidecarChildEnvelopePublicationLabel,
                    derive_sidecar_child_envelope_policy,
                )
                from trader.application.sidecar_child_input_content import (
                    SidecarChildInputContentRejection,
                    derive_sidecar_child_input_content,
                    resolve_sidecar_child_input_content,
                )
                from trader.application.sidecar_child_input_content_root import (
                    initialize_sidecar_child_input_content_root,
                    verify_sidecar_child_input_content_root,
                )
                from trader.application.sidecar_child_input_publication import (
                    SidecarChildInputPublicationDisposition,
                    publish_sidecar_child_input_content,
                )
                from trader.persistence.sidecar_child_input_content_read import (
                    SidecarChildInputContentReadRejection,
                )

                publication_root = Path(request["v3_store_path"]).parent / (
                    _SPAWN_COMPLETION_CHILD_REGISTRATION_ROOT_NAME
                    if request["port_mode"]
                    == PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION
                    else _SPAWN_COMPLETION_INPUT_PUBLICATION_ROOT_NAME
                )
                if publication_root.exists():
                    raise ValueError(
                        "the V3-06N publication root is not a fresh "
                        "absent path; the application port fails closed"
                    ) from None
                root_identity = initialize_sidecar_child_input_content_root(
                    publication_root
                )
                if (
                    verify_sidecar_child_input_content_root(
                        publication_root
                    )
                    != root_identity
                ):
                    raise ValueError(
                        "the V3-06N initialized publication root did "
                        "not verify byte-identically"
                    ) from None
                publication_ordinal = (
                    _SPAWN_COMPLETION_INPUT_PUBLICATION_ORDINAL
                )
                other_ordinal = (
                    _SPAWN_COMPLETION_INPUT_PUBLICATION_OTHER_ORDINAL
                )
                published_content = derive_sidecar_child_input_content(
                    completion_result, publication_ordinal
                )
                other_content = derive_sidecar_child_input_content(
                    completion_result, other_ordinal
                )
                source_payload = encode_sidecar_child_binding_source_payload(
                    completion_result
                )
                for derived in (published_content, other_content):
                    if (
                        type(derived.ref) is not str
                        or not derived.ref.startswith(
                            "v3://child-inputs/sha256:"
                        )
                        or len(derived.ref)
                        != len("v3://child-inputs/sha256:") + 64
                        or not set(
                            derived.ref[
                                len("v3://child-inputs/sha256:"):
                            ]
                        ) <= _LOWERCASE_HEX
                        or len(derived.sha256) != 64
                        or not set(derived.sha256) <= _LOWERCASE_HEX
                        or derived.store_path
                        != "child-inputs/sha256/"
                        + derived.sha256[:2]
                        + "/"
                        + derived.sha256
                        + ".json"
                        or not derived.payload
                        or hashlib.sha256(derived.payload).hexdigest()
                        != derived.sha256
                    ):
                        raise ValueError(
                            "the V3-06N derived D3B content is not the "
                            "exact canonical ref, digest, store path, "
                            "and bounded bytes"
                        ) from None
                if (
                    published_content.sha256 == other_content.sha256
                    or published_content.ref == other_content.ref
                    or published_content.payload == other_content.payload
                ):
                    raise ValueError(
                        "the V3-06N two unit contents are not distinct"
                    ) from None

                def _assert_other_unit_typed_absent():
                    # The strict-API absence proof for the other unit:
                    # the resolver over its own exact derived canonical
                    # reference must fail with the read seam's fixed
                    # typed value-free rejection — whichever of the two
                    # fixed absent-leaf texts its absent shard or leaf
                    # takes — and never return content.
                    try:
                        resolve_sidecar_child_input_content(
                            publication_root,
                            completion_result,
                            other_ordinal,
                            other_content.ref,
                        )
                    except SidecarChildInputContentReadRejection as error:
                        if (
                            str(error)
                            not in (
                                SPAWN_COMPLETION_INPUT_PUBLICATION_ABSENT_TEXTS
                            )
                            or error.__cause__ is not None
                        ):
                            raise
                    else:
                        raise ValueError(
                            "the V3-06N other unit unexpectedly "
                            "resolved published content"
                        ) from None

                _assert_other_unit_typed_absent()

                def _publication_leaf_state():
                    # The exact-authorized-leaf observation of the one
                    # published digest: the three fixed protocol names
                    # alone, each opened read-only no-follow, with
                    # bytes, private mode, link count, and OS file
                    # identity taken from the same pinned descriptor.
                    # No directory is ever enumerated and no other leaf
                    # is ever opened.
                    shard = (
                        publication_root
                        / "child-inputs"
                        / "sha256"
                        / published_content.sha256[:2]
                    )
                    leaf_names = (
                        published_content.sha256 + ".json",
                        "."
                        + published_content.sha256
                        + ".publication-intent.v1.json",
                        "."
                        + published_content.sha256
                        + ".publication-commit.v1.json",
                    )
                    observed = {}
                    for leaf_name in leaf_names:
                        descriptor = os.open(
                            shard / leaf_name,
                            os.O_RDONLY
                            | getattr(os, "O_NOFOLLOW", 0)
                            | getattr(os, "O_BINARY", 0),
                        )
                        try:
                            info = os.fstat(descriptor)
                            data = b""
                            while True:
                                chunk = os.read(descriptor, 65536)
                                if not chunk:
                                    break
                                data += chunk
                        finally:
                            os.close(descriptor)
                        observed[leaf_name] = (
                            data,
                            stat.S_IMODE(info.st_mode),
                            info.st_nlink,
                            format(info.st_dev, "x"),
                            format(info.st_ino, "x"),
                        )
                    shard_info = os.stat(shard, follow_symlinks=False)
                    return observed, stat.S_IMODE(shard_info.st_mode)

                def _assert_published_leaf_state(observed, shard_mode):
                    content_name = published_content.sha256 + ".json"
                    intent_name = (
                        "."
                        + published_content.sha256
                        + ".publication-intent.v1.json"
                    )
                    commit_name = (
                        "."
                        + published_content.sha256
                        + ".publication-commit.v1.json"
                    )
                    content_bytes, content_mode, content_links = (
                        observed[content_name][:3]
                    )
                    content_device, content_file = observed[content_name][3:]
                    if (
                        shard_mode != 0o700
                        or content_bytes != published_content.payload
                        or content_mode != 0o600
                        or content_links != 1
                    ):
                        raise ValueError(
                            "the V3-06N canonical content leaf is not "
                            "the exact single-linked private bytes in "
                            "its private shard"
                        ) from None
                    intent_bytes = observed[intent_name][0]
                    commit_bytes = observed[commit_name][0]
                    for record_name, record_bytes in (
                        (intent_name, intent_bytes),
                        (commit_name, commit_bytes),
                    ):
                        if (
                            observed[record_name][1] != 0o600
                            or observed[record_name][2] != 1
                        ):
                            raise ValueError(
                                "the V3-06N durable publication record "
                                "is not a private single-linked leaf"
                            ) from None
                    try:
                        intent_fields = json.loads(
                            intent_bytes.decode("utf-8")
                        )
                        commit_fields = json.loads(
                            commit_bytes.decode("utf-8")
                        )
                    except (UnicodeDecodeError, ValueError):
                        raise ValueError(
                            "the V3-06N durable publication records are "
                            "not strict UTF-8 JSON"
                        ) from None
                    record_key_set = {
                        "$schema",
                        "publication_id",
                        "source_payload_sha256",
                        "unit_ordinal",
                        "child_input_ref",
                        "child_input_sha256",
                        "payload_size",
                        "nonce",
                        "staged_file_identity",
                    }
                    commit_key_set = {
                        "$schema",
                        "publication_id",
                        "intent_sha256",
                        "source_payload_sha256",
                        "unit_ordinal",
                        "child_input_ref",
                        "child_input_sha256",
                        "payload_size",
                        "nonce",
                        "target_file_identity",
                    }
                    # The strict canonical record re-encode goes through
                    # the stdlib's configured encoder over the exact
                    # frozen profile — byte-identical to a dumps call
                    # with the same sort_keys/separators/
                    # ensure_ascii/allow_nan settings, because dumps
                    # with any non-default keyword is exactly
                    # ``JSONEncoder(**kw).encode`` — so this
                    # byte-equality check against the on-disk record
                    # stays fully equivalent while the module keeps
                    # its frozen single ``json.dumps`` call inside the
                    # 06B mint helper (the 06C boundary guard).
                    canonical_record_codec = json.JSONEncoder(
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    for fields, key_set, record_bytes in (
                        (intent_fields, record_key_set, intent_bytes),
                        (commit_fields, commit_key_set, commit_bytes),
                    ):
                        if (
                            type(fields) is not dict
                            or set(fields) != key_set
                            or canonical_record_codec.encode(
                                fields
                            ).encode("utf-8")
                            != record_bytes
                        ):
                            raise ValueError(
                                "the V3-06N durable publication record "
                                "is not the exact canonical key set and "
                                "bytes"
                            ) from None
                        if (
                            fields["unit_ordinal"] != publication_ordinal
                            or fields["child_input_ref"]
                            != published_content.ref
                            or fields["child_input_sha256"]
                            != published_content.sha256
                            or fields["source_payload_sha256"]
                            != source_payload.sha256
                            or fields["payload_size"]
                            != len(published_content.payload)
                            or type(fields["nonce"]) is not str
                            or len(fields["nonce"]) != 32
                            or not set(fields["nonce"]) <= _LOWERCASE_HEX
                            or type(fields["publication_id"]) is not str
                            or not fields["publication_id"].startswith(
                                "v3cip_"
                            )
                            or len(fields["publication_id"])
                            != len("v3cip_") + 64
                            or not set(
                                fields["publication_id"][
                                    len("v3cip_"):
                                ]
                            ) <= _LOWERCASE_HEX
                        ):
                            raise ValueError(
                                "the V3-06N durable publication record "
                                "does not bind the exact source, unit, "
                                "ref, digest, and size"
                            ) from None
                    if (
                        intent_fields["$schema"]
                        != (
                            "v3.sidecar-child-input-publication-intent.v1"
                        )
                        or commit_fields["$schema"]
                        != (
                            "v3.sidecar-child-input-publication-commit.v1"
                        )
                        or intent_fields["nonce"]
                        != commit_fields["nonce"]
                        or intent_fields["publication_id"]
                        != commit_fields["publication_id"]
                        or commit_fields["intent_sha256"]
                        != hashlib.sha256(intent_bytes).hexdigest()
                    ):
                        raise ValueError(
                            "the V3-06N commit record is not bound to "
                            "the exact intent bytes and nonce"
                        ) from None
                    if (
                        intent_fields["staged_file_identity"]
                        != {
                            "kind": "posix-dev-ino-v1",
                            "device": content_device,
                            "file": content_file,
                        }
                        or commit_fields["target_file_identity"]
                        != {
                            "kind": "posix-dev-ino-v1",
                            "device": content_device,
                            "file": content_file,
                        }
                    ):
                        raise ValueError(
                            "the V3-06N publication records are not "
                            "bound to the exact target file identity"
                        ) from None

                first_publication = publish_sidecar_child_input_content(
                    publication_root,
                    completion_result,
                    publication_ordinal,
                )
                if first_publication is not (
                    SidecarChildInputPublicationDisposition.COMMITTED
                ):
                    raise ValueError(
                        "the V3-06N fresh publication did not return "
                        "the sole committed disposition"
                    ) from None
                resolved_content = resolve_sidecar_child_input_content(
                    publication_root,
                    completion_result,
                    publication_ordinal,
                    published_content.ref,
                )
                if (
                    type(resolved_content) is not type(published_content)
                    or resolved_content != published_content
                    or resolved_content.payload != published_content.payload
                    or resolved_content.sha256 != published_content.sha256
                    or resolved_content.ref != published_content.ref
                ):
                    raise ValueError(
                        "the V3-06N strict resolution is not the exact "
                        "derived D3B canonical value"
                    ) from None
                leaves_after_publication, shard_mode_after = (
                    _publication_leaf_state()
                )
                _assert_published_leaf_state(
                    leaves_after_publication, shard_mode_after
                )
                _assert_other_unit_typed_absent()
                # The exact same-request replay: the identical root,
                # the identical genuine completion object, and the
                # identical fixed ordinal — never another spawn — must
                # return the same sole committed disposition while the
                # replay's own complete record-chain, single-link, and
                # durability re-verification leaves every exact leaf
                # byte-, mode-, link-, and identity-identical with no
                # new leaf of any kind.
                replay_publication = publish_sidecar_child_input_content(
                    publication_root,
                    completion_result,
                    publication_ordinal,
                )
                if replay_publication is not (
                    SidecarChildInputPublicationDisposition.COMMITTED
                ):
                    raise ValueError(
                        "the V3-06N exact same-request publication "
                        "replay did not return the same committed "
                        "disposition"
                    ) from None
                leaves_after_replay, shard_mode_after_replay = (
                    _publication_leaf_state()
                )
                if (
                    leaves_after_replay != leaves_after_publication
                    or shard_mode_after_replay != shard_mode_after
                ):
                    raise ValueError(
                        "the V3-06N exact replay changed any exact "
                        "authorized leaf or the shard mode"
                    ) from None
                if (
                    resolve_sidecar_child_input_content(
                        publication_root,
                        completion_result,
                        publication_ordinal,
                        published_content.ref,
                    )
                    != published_content
                ):
                    raise ValueError(
                        "the V3-06N post-replay strict resolution "
                        "drifted from the exact derived value"
                    ) from None
                _assert_other_unit_typed_absent()
                # The one controlled invalid built-in integer ordinal:
                # an exact int strictly outside the two-unit inventory.
                # The unchanged d4b1 derivation alone rejects it with
                # the fixed typed value-free ordinal message before
                # any filesystem fact is derived or touched, so not
                # one byte is written anywhere — proven again below by
                # the exact leaf state, the strict resolutions, and
                # the verified root identity all staying exactly as
                # the replay left them.
                try:
                    publish_sidecar_child_input_content(
                        publication_root,
                        completion_result,
                        _SPAWN_COMPLETION_INPUT_PUBLICATION_INVALID_ORDINAL,
                    )
                except SidecarChildInputContentRejection as error:
                    if (
                        str(error)
                        != (
                            SPAWN_COMPLETION_INPUT_PUBLICATION_ORDINAL_REJECTION_TEXT
                        )
                        or error.__cause__ is not None
                    ):
                        raise
                else:
                    raise ValueError(
                        "the V3-06N invalid ordinal unexpectedly "
                        "published content"
                    ) from None
                leaves_after_bad_request, shard_mode_after_bad = (
                    _publication_leaf_state()
                )
                if (
                    leaves_after_bad_request != leaves_after_replay
                    or shard_mode_after_bad != shard_mode_after_replay
                    or resolve_sidecar_child_input_content(
                        publication_root,
                        completion_result,
                        publication_ordinal,
                        published_content.ref,
                    )
                    != published_content
                ):
                    raise ValueError(
                        "the V3-06N controlled bad request changed any "
                        "exact authorized leaf or strict resolution"
                    ) from None
                _assert_other_unit_typed_absent()
                if (
                    verify_sidecar_child_input_content_root(
                        publication_root
                    )
                    != root_identity
                ):
                    raise ValueError(
                        "the V3-06N publication root identity drifted"
                    ) from None
                # Publication grants no registration authority: the
                # unchanged pure d4c1 policy over the same genuine
                # completion still labels every source-bound child
                # candidate's input publication exactly ``unverified``
                # — the committed content leaf alone never upgrades
                # that label — and the selected candidate still binds
                # this exact published ref and digest.
                publication_policy = derive_sidecar_child_envelope_policy(
                    completion_result, occurrence.parent_job
                )
                selected_candidates = [
                    candidate
                    for candidate in publication_policy.candidates
                    if candidate.unit_ordinal == publication_ordinal
                ]
                if (
                    len(publication_policy.candidates) != 2
                    or len(selected_candidates) != 1
                    or any(
                        candidate.input_publication
                        is not SidecarChildEnvelopePublicationLabel.UNVERIFIED
                        for candidate in publication_policy.candidates
                    )
                    or selected_candidates[0].input_ref
                    != published_content.ref
                    or selected_candidates[0].input_hash
                    != published_content.sha256
                ):
                    raise ValueError(
                        "the V3-06N publication did not preserve the "
                        "source-bound child candidate's explicit "
                        "unverified label over this exact content"
                    ) from None
                if (
                    request["port_mode"]
                    == PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION
                ):
                    # V3-06O first exercises D4C2 against exactly one
                    # published ordinal. The genuine entry must reject
                    # the absent sibling's committed input proof before
                    # any jobs/bindings change.
                    from trader.application.sidecar_child_claim import (
                        SidecarChildClaimCommand,
                        claim_sidecar_child_job,
                    )
                    from trader.application.sidecar_child_envelope_policy import (
                        derive_sidecar_child_envelope_policy,
                    )
                    from trader.application.sidecar_child_registration import (
                        SidecarChildRegistrationAuthorization,
                        register_sidecar_child_jobs,
                    )
                    from trader.application.sidecar_child_start import (
                        SidecarChildStartCommand,
                        start_sidecar_child_job,
                    )
                    from trader.persistence.errors import (
                        SidecarChildInputPublicationReadRejection,
                    )
                    from trader.persistence.sidecar_child_claim_store import (
                        SidecarChildClaimDisposition,
                    )
                    from trader.persistence.sidecar_child_input_publication_read import (  # noqa: E501
                        _VERIFICATION_CONFLICT_TEXT,
                    )
                    from trader.persistence.sidecar_child_registration_store import (
                        SidecarChildRegistrationDisposition,
                    )
                    from trader.persistence.sidecar_child_start_store import (
                        _KERNEL_REJECTION_TEXT as _START_KERNEL_REJECTION_TEXT,
                    )
                    from trader.persistence.sidecar_child_start_store import (
                        SidecarChildStartDisposition,
                        SidecarChildStartStoreRejection,
                    )

                    authorization = SidecarChildRegistrationAuthorization(
                        claim_token=request["claim_token"],
                        expected_attempt_count=request["expected_attempt_count"],
                        occurred_at=_parse_request_utc(request["occurred_at"]),
                    )

                    def _registration_counts():
                        return (
                            store.conn.execute("SELECT count(*) FROM jobs").fetchone()[
                                0
                            ],
                            store.conn.execute(
                                "SELECT count(*) FROM job_transition_events"
                            ).fetchone()[0],
                            store.conn.execute(
                                "SELECT count(*) FROM "
                                "daily_review_sidecar_child_job_bindings"
                            ).fetchone()[0],
                        )

                    counts_before_partial = _registration_counts()
                    partial_policy = derive_sidecar_child_envelope_policy(
                        completion_result, occurrence.parent_job
                    )
                    try:
                        register_sidecar_child_jobs(
                            store,
                            publication_root,
                            completion_result,
                            occurrence.parent_job,
                            partial_policy,
                            authorization=authorization,
                        )
                    except SidecarChildInputPublicationReadRejection as error:
                        if (
                            str(error) != _VERIFICATION_CONFLICT_TEXT
                            or error.__cause__ is not None
                            or error.__context__ is not None
                            or not error.__suppress_context__
                        ):
                            raise ValueError(
                                "the V3-06O missing-sibling rejection was "
                                "not the fixed typed value-free outcome"
                            ) from None
                    else:
                        raise ValueError(
                            "the V3-06O partial input batch unexpectedly "
                            "registered child jobs"
                        ) from None
                    if (
                        _registration_counts() != counts_before_partial
                        or counts_before_partial[0] != 1
                        or counts_before_partial[2] != 0
                    ):
                        raise ValueError(
                            "the V3-06O missing-sibling rejection changed "
                            "the initial jobs/events/bindings state"
                        ) from None

                    # Publish the exact missing ordinal through the
                    # existing D4B2B2B boundary, then use the real D4C2
                    # seam for one atomic full-batch registration and
                    # one exact same-request replay.
                    second_publication = publish_sidecar_child_input_content(
                        publication_root,
                        completion_result,
                        other_ordinal,
                    )
                    if second_publication is not (
                        SidecarChildInputPublicationDisposition.COMMITTED
                    ):
                        raise ValueError(
                            "the V3-06O sibling input did not commit"
                        ) from None
                    if (
                        resolve_sidecar_child_input_content(
                            publication_root,
                            completion_result,
                            other_ordinal,
                            other_content.ref,
                        )
                        != other_content
                        or verify_sidecar_child_input_content_root(publication_root)
                        != root_identity
                    ):
                        raise ValueError(
                            "the V3-06O full input batch failed strict "
                            "resolution or root verification"
                        ) from None
                    registration_policy = derive_sidecar_child_envelope_policy(
                        completion_result, occurrence.parent_job
                    )
                    registration = register_sidecar_child_jobs(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        authorization=authorization,
                    )
                    full_counts = _registration_counts()
                    if (
                        registration.disposition
                        is not SidecarChildRegistrationDisposition.REGISTERED
                        or registration.occurrence_id
                        != registration_policy.occurrence_id
                        or len(registration.children) != 2
                        or len(registration.rows) != 2
                        or full_counts[0] != 3
                        or full_counts[2] != 2
                    ):
                        raise ValueError(
                            "the V3-06O D4C2 call did not persist exactly "
                            "the complete two-child batch"
                        ) from None
                    for ordinal, (candidate, child, row) in enumerate(
                        zip(
                            registration_policy.candidates,
                            registration.children,
                            registration.rows,
                        ),
                        start=1,
                    ):
                        if (
                            row["unit_ordinal"] != ordinal
                            or child.identity.job_id != candidate.child_job_id
                            or child.status.value != "scheduled"
                            or child.attempt_count != 0
                            or child.max_attempts != 3
                            or child.input_ref != candidate.input_ref
                            or child.input_hash != candidate.input_hash
                            or row["child_job_snapshot"]
                            != candidate.snapshot_payload.payload
                            or row["child_job_fingerprint"]
                            != candidate.snapshot_payload.sha256
                            or row["registered_at"] != registration.registered_at
                            or row["source_checkpoint_sequence"] != 4
                            or row["source_checkpoint_id"]
                            != completion_record.checkpoint_id
                            or row["parent_job_id"]
                            != occurrence.parent_job.identity.job_id
                        ):
                            raise ValueError(
                                "the V3-06O persisted registration differs "
                                "from its ordered immutable candidate batch"
                            ) from None
                        if store.job_repository().get(child.identity.job_id) != child:
                            raise ValueError(
                                "the V3-06O persisted child job differs "
                                "from its exact initial snapshot"
                            ) from None
                    replayed_registration = register_sidecar_child_jobs(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        authorization=authorization,
                    )
                    if (
                        replayed_registration.disposition
                        is not SidecarChildRegistrationDisposition.EXACT_REPLAY
                        or replayed_registration.registered_at
                        != registration.registered_at
                        or replayed_registration.children != registration.children
                        or replayed_registration.rows != registration.rows
                        or _registration_counts() != (3, counts_before_partial[1], 2)
                    ):
                        raise ValueError(
                            "the V3-06O exact replay changed durable identity, "
                            "registration time, or the complete batch"
                        ) from None
                    # V3-06P spends exactly one already-registered child
                    # through the genuine D4C3 and D4C4 seams. The fixed
                    # ordinal is the same first input published above; no
                    # queue scan or sibling selection is involved.
                    selected_candidate = registration_policy.candidates[0]
                    selected_initial = registration.children[0]
                    sibling_initial = registration.children[1]
                    child_span = (
                        selected_initial.deadline_at - selected_initial.scheduled_at
                    )
                    claim_at = selected_initial.scheduled_at + child_span / 2
                    lease_until = claim_at + child_span / 8
                    claim_command = SidecarChildClaimCommand(
                        child_job_id=selected_candidate.child_job_id,
                        idempotency_key="v3-06p-claim-ordinal-1",
                        expected_attempt_count=0,
                        occurred_at=claim_at,
                        lease_owner="v3-06p-synthetic-owner",
                        claim_token="v3-06p-synthetic-claim-capability",
                        lease_until=lease_until,
                    )
                    claimed = claim_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        claim_command,
                    )
                    if (
                        claimed.disposition is not SidecarChildClaimDisposition.CLAIMED
                        or claimed.child_job_id != selected_candidate.child_job_id
                        or claimed.result.prior_status.value != "scheduled"
                        or claimed.result.result_status.value != "claimed"
                        or claimed.result.prior_attempt_count != 0
                        or claimed.result.result_attempt_count != 1
                        or claimed.result.job.lease_until != lease_until
                    ):
                        raise ValueError(
                            "the V3-06P D4C3 call did not claim the fixed "
                            "registered child"
                        ) from None
                    claimed_counts = _registration_counts()
                    replayed_claim = claim_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        claim_command,
                    )
                    if (
                        replayed_claim.disposition
                        is not SidecarChildClaimDisposition.EXACT_REPLAY
                        or replayed_claim.result != claimed.result
                        or _registration_counts() != claimed_counts
                    ):
                        raise ValueError(
                            "the V3-06P exact claim replay added a child event"
                        ) from None
                    claimed_job = store.job_repository().get(
                        selected_candidate.child_job_id
                    )
                    if claimed_job != claimed.result.job:
                        raise ValueError(
                            "the V3-06P durable claim differs from its exact result"
                        ) from None
                    start_at = claim_at + child_span / 16
                    bad_start = SidecarChildStartCommand(
                        child_job_id=selected_candidate.child_job_id,
                        idempotency_key="v3-06p-start-wrong-token",
                        expected_attempt_count=1,
                        occurred_at=start_at,
                        claim_token="v3-06p-wrong-start-capability",
                    )
                    before_bad_start = (
                        _registration_counts(),
                        store.job_repository().get(selected_candidate.child_job_id),
                        store.job_repository().get(sibling_initial.identity.job_id),
                    )
                    try:
                        start_sidecar_child_job(
                            store,
                            publication_root,
                            completion_result,
                            occurrence.parent_job,
                            registration_policy,
                            bad_start,
                        )
                    except SidecarChildStartStoreRejection as error:
                        if (
                            str(error) != _START_KERNEL_REJECTION_TEXT
                            or claim_command.claim_token in str(error)
                            or claim_command.claim_token in repr(error)
                            or error.__cause__ is not None
                            or error.__context__ is not None
                            or not error.__suppress_context__
                        ):
                            raise ValueError(
                                "the V3-06P wrong-token START rejection was "
                                "not fixed and redacted"
                            ) from None
                    else:
                        raise ValueError(
                            "the V3-06P wrong-token START unexpectedly succeeded"
                        ) from None
                    if before_bad_start != (
                        _registration_counts(),
                        store.job_repository().get(selected_candidate.child_job_id),
                        store.job_repository().get(sibling_initial.identity.job_id),
                    ):
                        raise ValueError(
                            "the V3-06P rejected START changed a durable child fact"
                        ) from None
                    start_command = SidecarChildStartCommand(
                        child_job_id=selected_candidate.child_job_id,
                        idempotency_key="v3-06p-start-ordinal-1",
                        expected_attempt_count=claimed_job.attempt_count,
                        occurred_at=start_at,
                        claim_token=claimed_job.claim_token,
                    )
                    started = start_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        start_command,
                    )
                    if (
                        started.disposition is not SidecarChildStartDisposition.STARTED
                        or started.child_job_id != selected_candidate.child_job_id
                        or started.result.prior_status.value != "claimed"
                        or started.result.result_status.value != "running"
                        or started.result.result_attempt_count
                        != claimed_job.attempt_count
                        or started.result.job.started_at != start_at
                        or started.result.job.claim_token != claimed_job.claim_token
                        or started.result.job.lease_owner != claimed_job.lease_owner
                        or started.result.job.lease_until != claimed_job.lease_until
                    ):
                        raise ValueError(
                            "the V3-06P D4C4 call did not preserve claim "
                            "facts and request time"
                        ) from None
                    started_counts = _registration_counts()
                    replayed_start = start_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        start_command,
                    )
                    if (
                        replayed_start.disposition
                        is not SidecarChildStartDisposition.EXACT_REPLAY
                        or replayed_start.result != started.result
                        or _registration_counts() != started_counts
                    ):
                        raise ValueError(
                            "the V3-06P exact START replay added a child event"
                        ) from None
                    sibling_after = store.job_repository().get(
                        sibling_initial.identity.job_id
                    )
                    if (
                        sibling_after != sibling_initial
                        or _registration_counts()
                        != (3, counts_before_partial[1] + 2, 2)
                        or store.job_repository().get(selected_candidate.child_job_id)
                        != started.result.job
                    ):
                        raise ValueError(
                            "the V3-06P transition changed its sibling or "
                            "registration batch"
                        ) from None
                    # V3-06Q: one synthetic-input-only read-only STARTED
                    # child routed-task projection branch inside this
                    # exact run. The one genuine C5B task-binding
                    # evidence lineage is first re-proved read-only over
                    # the same open store and the same initialized
                    # private publication root through the existing
                    # verifier — the same reader seam the projection
                    # itself composes — and the unchanged C5C entry is
                    # then called with the exact genuine completion, its
                    # exact durable parent job, the exact d4c1-derived
                    # policy result of this run, and the selected fixed
                    # ordinal's explicit child job id. The returned
                    # projection, its one factory-minted RoutedAgentTask,
                    # every fingerprint, ref, and route value stays
                    # inside this task process; only the two fixed
                    # classifications below cross the Prefect result
                    # boundary.
                    from trader.agents.routing import (
                        JUDGE_A_ROUTE_POLICY,
                        RoutedAgentTask,
                        derive_agent_route_snapshot,
                    )
                    from trader.application.sidecar_child_routed_task_projection import (  # noqa: E501
                        _CHILD_NOT_RUNNING_TEXT,
                        SidecarChildRoutedTaskProjectionRejection,
                        SidecarStartedChildRoutedAgentTaskProjection,
                        project_started_sidecar_child_routed_agent_task,
                    )
                    from trader.application.sidecar_prepare_evidence_lineage import (
                        verify_sidecar_prepare_task_binding_evidence_lineage,
                    )
                    from trader.jobs import (
                        SIDECAR_PREPARE_JUDGE_A_ROLE,
                        derive_sidecar_prepare_route_id,
                        sidecar_prepare_task_spec_sha256,
                    )

                    def _projection_state():
                        # Snapshot the complete row contents, not only
                        # cardinalities: a count-preserving in-place
                        # update to any projected job, transition,
                        # binding, checkpoint, or C5B evidence row must
                        # also fail the zero-write comparison. These
                        # isolated synthetic rows (including any
                        # lease-token fields) stay in this task process.
                        def _rows(table_name: str):
                            return tuple(
                                tuple(row)
                                for row in store.conn.execute(
                                    f"SELECT * FROM {table_name} ORDER BY rowid"
                                )
                            )

                        return (
                            _registration_counts(),
                            store.conn.execute(
                                "SELECT count(*) FROM "
                                "daily_review_sidecar_checkpoints"
                            ).fetchone()[0],
                            store.conn.execute(
                                "SELECT count(*) FROM "
                                "daily_review_sidecar_prepare_task_"
                                "binding_evidence"
                            ).fetchone()[0],
                            repository.get(request["occurrence_id"]),
                            store.job_repository().get(
                                selected_candidate.child_job_id
                            ),
                            store.job_repository().get(
                                sibling_initial.identity.job_id
                            ),
                            tuple(
                                (
                                    table_name,
                                    _rows(table_name),
                                )
                                for table_name in (
                                    "jobs",
                                    "job_transition_events",
                                    "daily_review_sidecar_child_job_bindings",
                                    "daily_review_sidecar_checkpoints",
                                    "daily_review_sidecar_prepare_task_binding_evidence",
                                )
                            ),
                        )

                    projection_baseline = _projection_state()
                    if (
                        projection_baseline[0]
                        != (3, counts_before_partial[1] + 2, 2)
                        or projection_baseline[1] != 4
                        or projection_baseline[2] != 1
                        or len(projection_baseline[3].checkpoints) != 4
                    ):
                        raise ValueError(
                            "the V3-06Q baseline is not the exact post-START "
                            "four-checkpoint two-child scene with one "
                            "committed task-binding evidence batch"
                        ) from None
                    evidence_record = (
                        verify_sidecar_prepare_task_binding_evidence_lineage(
                            store,
                            request["occurrence_id"],
                            root=publication_root,
                        )
                    )
                    evidence_task = None
                    for task_evidence in evidence_record.evidence.tasks:
                        if task_evidence.ordinal == selected_candidate.unit_ordinal:
                            evidence_task = task_evidence
                    projection = project_started_sidecar_child_routed_agent_task(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        selected_candidate.child_job_id,
                    )
                    routed = projection.routed_task
                    minted = routed.task
                    provenance = minted.expected_provenance
                    current_judge_a = derive_agent_route_snapshot(
                        JUDGE_A_ROUTE_POLICY
                    )
                    if evidence_task is None:
                        raise ValueError(
                            "the V3-06Q selected unit has no verified evidence task"
                        ) from None
                    projection_checks = (
                        (
                            "projection_type",
                            type(projection)
                            is SidecarStartedChildRoutedAgentTaskProjection,
                        ),
                        ("routed_task_type", type(routed) is RoutedAgentTask),
                        (
                            "child_id",
                            projection.child_job_id
                            == selected_candidate.child_job_id,
                        ),
                        (
                            "occurrence_id",
                            projection.occurrence_id == request["occurrence_id"],
                        ),
                        (
                            "ordinal",
                            projection.unit_ordinal
                            == selected_candidate.unit_ordinal,
                        ),
                        ("batch_count", projection.batch_unit_count == 2),
                        ("event_count", projection.transition_event_count == 2),
                        ("route_snapshot", routed.snapshot == current_judge_a),
                        (
                            "evidence_role",
                            evidence_task.role == SIDECAR_PREPARE_JUDGE_A_ROLE,
                        ),
                        (
                            "route_fingerprint",
                            evidence_task.route_fingerprint
                            == current_judge_a.route_fingerprint,
                        ),
                        (
                            "route_id",
                            evidence_task.route_id
                            == derive_sidecar_prepare_route_id(
                                current_judge_a.route_fingerprint
                            ),
                        ),
                        (
                            "task_id",
                            minted.identity.task_id == evidence_task.task_id,
                        ),
                        (
                            "subject_id",
                            minted.identity.subject_id == evidence_task.subject_id,
                        ),
                        (
                            "task_type",
                            minted.identity.task_type == current_judge_a.task_type,
                        ),
                        (
                            "ordered_refs",
                            tuple(
                                (item.ref, item.sha256) for item in minted.input_refs
                            )
                            == tuple(
                                (item.ref, item.sha256)
                                for item in evidence_task.input_refs
                            ),
                        ),
                        ("created_at", minted.created_at == evidence_task.created_at),
                        (
                            "decision_cutoff",
                            minted.decision_cutoff
                            == evidence_task.decision_cutoff,
                        ),
                        ("deadline", minted.deadline == evidence_task.deadline),
                        (
                            "invocation_id",
                            provenance.invocation_id == evidence_task.invocation_id,
                        ),
                        (
                            "code_revision",
                            provenance.code_revision == evidence_task.code_revision,
                        ),
                        (
                            "recomputed_digest",
                            sidecar_prepare_task_spec_sha256(
                                task_id=minted.identity.task_id,
                                subject_id=minted.identity.subject_id,
                                input_refs=tuple(
                                    (item.ref, item.sha256)
                                    for item in minted.input_refs
                                ),
                                created_at=minted.created_at,
                                decision_cutoff=minted.decision_cutoff,
                                deadline=minted.deadline,
                                invocation_id=provenance.invocation_id,
                                code_revision=provenance.code_revision,
                                route_fingerprint=routed.snapshot.route_fingerprint,
                            )
                            == evidence_task.task_spec_sha256,
                        ),
                        (
                            "reported_digest",
                            projection.task_spec_sha256
                            == evidence_task.task_spec_sha256,
                        ),
                        (
                            "event_fingerprint",
                            len(projection.event_head_fingerprint) == 64
                            and set(projection.event_head_fingerprint)
                            <= _LOWERCASE_HEX,
                        ),
                        (
                            "source_fingerprint",
                            len(projection.source_batch_fingerprint) == 64
                            and set(projection.source_batch_fingerprint)
                            <= _LOWERCASE_HEX,
                        ),
                    )
                    if not all(matches for _, matches in projection_checks):
                        raise ValueError(
                            "the V3-06Q projection did not reproduce the "
                            "verified task-binding evidence over the current "
                            "judge A route identity"
                        ) from None
                    if _projection_state() != projection_baseline:
                        raise ValueError(
                            "the V3-06Q projection changed any durable job, "
                            "event, binding, checkpoint, or evidence fact"
                        ) from None
                    # The still-SCHEDULED sibling through the same seam:
                    # the one fixed-type fail-closed projection rejection
                    # with zero writes on either side of it.
                    try:
                        project_started_sidecar_child_routed_agent_task(
                            store,
                            publication_root,
                            completion_result,
                            occurrence.parent_job,
                            registration_policy,
                            sibling_initial.identity.job_id,
                        )
                    except SidecarChildRoutedTaskProjectionRejection as error:
                        if (
                            str(error) != _CHILD_NOT_RUNNING_TEXT
                            or error.__cause__ is not None
                            or error.__context__ is not None
                            or not error.__suppress_context__
                        ):
                            raise ValueError(
                                "the V3-06Q scheduled-sibling rejection was "
                                "not the fixed typed value-free outcome"
                            ) from None
                    else:
                        raise ValueError(
                            "the V3-06Q scheduled-sibling projection "
                            "unexpectedly succeeded"
                        ) from None
                    if _projection_state() != projection_baseline:
                        raise ValueError(
                            "the V3-06Q sibling rejection changed any "
                            "durable job, event, binding, checkpoint, or "
                            "evidence fact"
                        ) from None
                    # V3-06R: one additive read-only dispatch-intent
                    # boundary proof branch inside this exact run. The
                    # existing public C5D1 entry is invoked with its
                    # six existing proof handles only — this same open
                    # isolated store, the same explicit initialized
                    # publication root, the exact genuine completion,
                    # its exact durable parent DomainJob, the exact
                    # d4c1-derived policy result of this run, and the
                    # selected truly RUNNING child's explicit job id —
                    # never a profile, evidence, source, verifier,
                    # token, fingerprint, or clock argument. The
                    # proof's own current-time boundary is pinned
                    # strictly inside the selected child's durable
                    # synthetic lease through the focused c5d1 seam
                    # suite's existing module-private canonical-time
                    # freeze, and the real seam is restored immediately
                    # after the one call: no system time and no
                    # production clock is ever altered. The redacted
                    # proof, its lease instant, route fingerprint,
                    # profile id, and every route/task detail stay
                    # inside this task process; the run's Prefect
                    # result gains only the one fixed classification
                    # below. The proof is a read-only report only — no
                    # INTENT, no pre-call marker, no outcome or result
                    # handling, and no dispatch, authorize, provider,
                    # transport, or runtime call exists here — and the
                    # exact persisted trusted profile-evidence source
                    # remains undecided and is never simulated.
                    # The freeze delta below is bound through a
                    # branch-local alias on purpose: this same port
                    # function's 06M branch binds ``timedelta`` as a
                    # function-local import, so a bare-``timedelta``
                    # closure in this branch would capture that sibling
                    # branch's unassigned cell, and the raising seam
                    # read would normalize into the proof's fixed
                    # boundary-clock rejection.
                    from datetime import timedelta as _boundary_timedelta

                    from trader.application.sidecar_child_dispatch_intent_boundary import (  # noqa: E501
                        SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT,
                        SidecarDispatchIntentMissingBinding,
                        prove_started_sidecar_child_dispatch_intent_boundary,
                    )

                    running_job = store.job_repository().get(
                        selected_candidate.child_job_id
                    )
                    if (
                        running_job is None
                        or running_job.status.value != "running"
                        or running_job.lease_owner is None
                        or running_job.lease_until is None
                    ):
                        raise ValueError(
                            "the V3-06R selected child is not the exact "
                            "leased RUNNING child"
                        ) from None
                    frozen_missing_binding = (
                        SidecarDispatchIntentMissingBinding.AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE  # noqa: E501
                    )
                    boundary_port_calls = (
                        stub_provider.spawn_calls,
                        second_stub.spawn_calls,
                        tuple(completion_source.calls),
                        completion_source.append_calls,
                        tuple(replay_source.calls),
                        replay_source.append_calls,
                    )
                    boundary_baseline = _projection_state()
                    boundary_module = sys.modules[
                        "trader.application."
                        "sidecar_child_dispatch_intent_boundary"
                    ]
                    real_current_utc_instant = (
                        boundary_module._current_utc_instant
                    )
                    boundary_module._current_utc_instant = lambda: (
                        running_job.lease_until - _boundary_timedelta(microseconds=1)
                    )
                    try:
                        boundary_proof = (
                            prove_started_sidecar_child_dispatch_intent_boundary(
                                store,
                                publication_root,
                                completion_result,
                                occurrence.parent_job,
                                registration_policy,
                                selected_candidate.child_job_id,
                            )
                        )
                    finally:
                        boundary_module._current_utc_instant = (
                            real_current_utc_instant
                        )
                    # The selected source, anchored event count, current
                    # route/profile, and live synthetic lease are all
                    # observable in-process here, and the one frozen
                    # blocked report names the exact missing trusted
                    # binding and the two exact missing V2b interfaces.
                    if (
                        boundary_proof.child_job_id
                        != selected_candidate.child_job_id
                        or boundary_proof.occurrence_id
                        != request["occurrence_id"]
                        or boundary_proof.unit_ordinal
                        != selected_candidate.unit_ordinal
                        or boundary_proof.batch_unit_count != 2
                        or boundary_proof.transition_event_count
                        != projection.transition_event_count
                        or boundary_proof.transition_event_count != 2
                        or boundary_proof.attempt_count
                        != running_job.attempt_count
                        or boundary_proof.lease_held is not True
                        or boundary_proof.lease_until
                        != running_job.lease_until
                        or boundary_proof.task_spec_sha256
                        != evidence_task.task_spec_sha256
                        or boundary_proof.route_fingerprint
                        != current_judge_a.route_fingerprint
                        or boundary_proof.route_fingerprint
                        != routed.snapshot.route_fingerprint
                        or boundary_proof.agent_profile_id
                        != routed.snapshot.agent_profile_id
                        or boundary_proof.missing_binding
                        is not frozen_missing_binding
                        or "OpenClawRuntimeProfileEvidenceSource"
                        not in SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT
                        or "OpenClawRuntimeProfileEvidenceVerifier"
                        not in SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT
                        or "caller-injected"
                        not in SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT
                        or frozen_missing_binding.value
                        != "authenticated-runtime-profile-evidence"
                    ):
                        raise ValueError(
                            "the V3-06R boundary proof did not observe "
                            "the selected child's source, anchored "
                            "chain, route/profile identity, and live "
                            "synthetic lease, or did not carry the one "
                            "frozen blocked report and missing-binding "
                            "member"
                        ) from None
                    if (
                        _projection_state() != boundary_baseline
                        or boundary_port_calls
                        != (
                            stub_provider.spawn_calls,
                            second_stub.spawn_calls,
                            tuple(completion_source.calls),
                            completion_source.append_calls,
                            tuple(replay_source.calls),
                            replay_source.append_calls,
                        )
                    ):
                        raise ValueError(
                            "the V3-06R boundary proof changed any "
                            "durable job, event, binding, checkpoint, "
                            "or evidence fact or performed any "
                            "additional port or provider call"
                        ) from None
                    # V3-06S: one additive synthetic pre-START recovery
                    # branch inside this exact run. The still-SCHEDULED
                    # second fixed ordinal — the one registered child
                    # the 06P claim/START never spent — is claimed
                    # exactly once through the same unchanged public
                    # D4C3 seam with its own explicit fixed synthetic
                    # UTC instants, lease owner, claim token, and
                    # remaining attempt count, and the identical
                    # request then replays exactly. The same named
                    # never-STARTed child is then recovered through
                    # the existing public D4C7B reclaim entry — one
                    # exact command whose occurrence equals the old
                    # lease expiry, the first reclaimable moment — and
                    # finally expired through the existing public
                    # D4C7C entry at exact hard-deadline equality,
                    # each preceded by one zero-write boundary
                    # rejection (one instant strictly before the lease
                    # expiry, one strictly before the deadline). Every
                    # step is bracketed by the same complete-row
                    # snapshot contract: the occurrence, the selected
                    # RUNNING child, both immutable bindings, the
                    # checkpoint chain, and the evidence rows stay
                    # byte-identical throughout; only the one named
                    # child's jobs row changes, and its event rows are
                    # the only rows ever appended after the exact
                    # prior prefix — exactly one per fresh transition
                    # and three across the whole branch, each proven
                    # to belong to the named child through the live
                    # table definition. The
                    # anchored event chain proves no START ever
                    # occurred — claim, reclaim, expire in persistent
                    # order. This characterizes the existing seams
                    # over synthetic durable events only: no process
                    # is restarted and no Prefect recovery, runtime
                    # scheduling, or production fault recovery is
                    # performed or claimed. The reclaim command,
                    # rotated token, lease instants, receipts, and
                    # every row value stay inside this task process;
                    # only the fixed classifications below cross the
                    # Prefect result boundary. The microsecond deltas
                    # are bound through a branch-local alias for the
                    # same closure reason the 06R branch records.
                    from datetime import timedelta as _prestart_timedelta

                    from trader.application.sidecar_child_expire import (
                        SidecarChildExpireCommand,
                        expire_sidecar_child_job,
                    )
                    from trader.application.sidecar_child_reclaim import (
                        SidecarChildReclaimCommand,
                        reclaim_sidecar_child_job,
                    )
                    from trader.jobs import (
                        ErrorClass,
                        ErrorClassification,
                        ErrorScope,
                        JobTransitionKind,
                    )
                    from trader.persistence.errors import (
                        SidecarChildExpireStoreRejection,
                        SidecarChildReclaimStoreRejection,
                    )
                    from trader.persistence.sidecar_child_expire_store import (
                        _BEFORE_DEADLINE_TEXT as _EXPIRE_BEFORE_DEADLINE_TEXT,
                    )
                    from trader.persistence.sidecar_child_expire_store import (
                        SidecarChildExpireDisposition,
                    )
                    from trader.persistence.sidecar_child_reclaim_store import (  # noqa: E501
                        _KERNEL_REJECTION_TEXT as _RECLAIM_KERNEL_REJECTION_TEXT,
                    )
                    from trader.persistence.sidecar_child_reclaim_store import (
                        SidecarChildReclaimDisposition,
                    )

                    sibling_candidate = registration_policy.candidates[1]
                    sibling_id = sibling_candidate.child_job_id
                    prestart_baseline = _projection_state()
                    if (
                        prestart_baseline != boundary_baseline
                        or prestart_baseline[0]
                        != (3, counts_before_partial[1] + 2, 2)
                        or prestart_baseline[4] != started.result.job
                        or prestart_baseline[5] != sibling_initial
                        or len(prestart_baseline[3].checkpoints) != 4
                    ):
                        raise ValueError(
                            "the V3-06S baseline is not the exact "
                            "post-boundary scene with the selected "
                            "RUNNING child and the still-SCHEDULED "
                            "registered sibling"
                        ) from None
                    prestart_port_calls = (
                        stub_provider.spawn_calls,
                        second_stub.spawn_calls,
                        tuple(completion_source.calls),
                        completion_source.append_calls,
                        tuple(replay_source.calls),
                        replay_source.append_calls,
                    )

                    def _table_job_id_column_index(table_name):
                        # The strict column-position derivation: the
                        # row-ownership proofs below never trust a
                        # hardcoded ordinal but read the live table
                        # definition through SQLite's own schema
                        # introspection, and a table without exactly
                        # one job_id column fails closed.
                        found = None
                        for column in store.conn.execute(
                            f"PRAGMA table_info({table_name})"
                        ):
                            if column[1] == "job_id":
                                if found is not None:
                                    found = None
                                    break
                                found = column[0]
                        if found is None:
                            raise ValueError(
                                "the V3-06S isolation proof could not "
                                "derive the job_id column position"
                            ) from None
                        return found

                    jobs_job_id_column = _table_job_id_column_index("jobs")
                    events_job_id_column = _table_job_id_column_index(
                        "job_transition_events"
                    )

                    def _assert_prestart_step_isolated(
                        before_state,
                        after_state,
                        named_job_id,
                        appended_event_count,
                    ):
                        # The one permitted change set of a V3-06S
                        # pre-START step: the occurrence, the selected
                        # RUNNING child, both immutable registration
                        # bindings, the checkpoint chain, and the C5B
                        # evidence rows compare equal as complete row
                        # contents — not only counts — the untouched
                        # sibling stays byte-for-byte equal, the jobs table
                        # changed exactly the named child's row, the
                        # whole-row event table is the exact prior
                        # prefix plus exactly appended_event_count
                        # appended rows each belonging to the named
                        # child (precisely one per fresh transition,
                        # three across the whole branch), and the
                        # count tuple increments exactly that once in
                        # its event member alone, so the persistent
                        # event sequence and order survive every step.
                        before_tables = dict(before_state[6])
                        after_tables = dict(after_state[6])
                        before_jobs = {
                            row[jobs_job_id_column]: row
                            for row in before_tables["jobs"]
                        }
                        after_jobs = {
                            row[jobs_job_id_column]: row
                            for row in after_tables["jobs"]
                        }
                        changed_jobs = {
                            job_id
                            for job_id in after_jobs
                            if after_jobs[job_id] != before_jobs[job_id]
                        }
                        before_events = before_tables[
                            "job_transition_events"
                        ]
                        after_events = after_tables[
                            "job_transition_events"
                        ]
                        appended_events = after_events[
                            len(before_events):
                        ]
                        unchanged_job_index = (
                            5
                            if named_job_id
                            == selected_candidate.child_job_id
                            else 4
                        )
                        if (
                            after_state[3] != before_state[3]
                            or after_state[unchanged_job_index]
                            != before_state[unchanged_job_index]
                            or after_state[0]
                            != (
                                before_state[0][0],
                                before_state[0][1] + appended_event_count,
                                before_state[0][2],
                            )
                            or after_tables[
                                "daily_review_sidecar_child_job_bindings"
                            ]
                            != before_tables[
                                "daily_review_sidecar_child_job_bindings"
                            ]
                            or after_tables[
                                "daily_review_sidecar_checkpoints"
                            ]
                            != before_tables[
                                "daily_review_sidecar_checkpoints"
                            ]
                            or after_tables[
                                "daily_review_sidecar_prepare_task_"
                                "binding_evidence"
                            ]
                            != before_tables[
                                "daily_review_sidecar_prepare_task_"
                                "binding_evidence"
                            ]
                            or set(after_jobs) != set(before_jobs)
                            or changed_jobs != {named_job_id}
                            or after_events[: len(before_events)]
                            != before_events
                            or len(appended_events)
                            != appended_event_count
                            or any(
                                row[events_job_id_column] != named_job_id
                                for row in appended_events
                            )
                        ):
                            raise ValueError(
                                "the V3-06S pre-START step changed any "
                                "fact outside the one named child"
                            ) from None

                    # The one initial claim of the still-SCHEDULED
                    # sibling through the unchanged public D4C3 seam.
                    sibling_span = (
                        sibling_initial.deadline_at
                        - sibling_initial.scheduled_at
                    )
                    sibling_claim_at = (
                        sibling_initial.scheduled_at + sibling_span / 2
                    )
                    sibling_lease_until = (
                        sibling_claim_at + sibling_span / 8
                    )
                    sibling_claim_command = SidecarChildClaimCommand(
                        child_job_id=sibling_id,
                        idempotency_key="v3-06s-claim-ordinal-2",
                        expected_attempt_count=0,
                        occurred_at=sibling_claim_at,
                        lease_owner="v3-06s-synthetic-owner",
                        claim_token="v3-06s-synthetic-claim-capability",
                        lease_until=sibling_lease_until,
                    )
                    sibling_claimed = claim_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        sibling_claim_command,
                    )
                    if (
                        sibling_claimed.disposition
                        is not SidecarChildClaimDisposition.CLAIMED
                        or sibling_claimed.child_job_id != sibling_id
                        or sibling_claimed.result.prior_status.value
                        != "scheduled"
                        or sibling_claimed.result.result_status.value
                        != "claimed"
                        or sibling_claimed.result.prior_attempt_count != 0
                        or sibling_claimed.result.result_attempt_count != 1
                        or sibling_claimed.result.job.lease_until
                        != sibling_lease_until
                    ):
                        raise ValueError(
                            "the V3-06S D4C3 call did not claim the "
                            "fixed still-SCHEDULED registered sibling"
                        ) from None
                    post_claim_state = _projection_state()
                    _assert_prestart_step_isolated(
                        prestart_baseline,
                        post_claim_state,
                        sibling_id,
                        1,
                    )
                    if _registration_counts() != (
                        3,
                        counts_before_partial[1] + 3,
                        2,
                    ):
                        raise ValueError(
                            "the V3-06S sibling claim did not append "
                            "exactly one transition event"
                        ) from None
                    sibling_claim_replayed = claim_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        sibling_claim_command,
                    )
                    if (
                        sibling_claim_replayed.disposition
                        is not SidecarChildClaimDisposition.EXACT_REPLAY
                        or sibling_claim_replayed.result
                        != sibling_claimed.result
                        or _projection_state() != post_claim_state
                        or _registration_counts()
                        != (3, counts_before_partial[1] + 3, 2)
                        or store.job_repository().get(sibling_id)
                        != sibling_claimed.result.job
                    ):
                        raise ValueError(
                            "the V3-06S exact sibling claim replay "
                            "added a child event or changed the "
                            "durable claim"
                        ) from None
                    # The zero-write reclaim boundary rejection: one
                    # instant strictly before the current lease expiry
                    # is not reclaimable, and the unchanged kernel
                    # refuses it with the fixed value-free rejection
                    # before any write.
                    sibling_early_reclaim = SidecarChildReclaimCommand(
                        child_job_id=sibling_id,
                        idempotency_key="v3-06s-reclaim-before-lease",
                        expected_attempt_count=1,
                        occurred_at=(
                            sibling_lease_until
                            - _prestart_timedelta(microseconds=1)
                        ),
                        lease_owner="v3-06s-synthetic-owner",
                        claim_token=(
                            "v3-06s-early-reclaim-capability"
                        ),
                        lease_until=(
                            sibling_lease_until + sibling_span / 8
                        ),
                    )
                    before_early_reclaim = _projection_state()
                    try:
                        reclaim_sidecar_child_job(
                            store,
                            publication_root,
                            completion_result,
                            occurrence.parent_job,
                            registration_policy,
                            sibling_early_reclaim,
                        )
                    except SidecarChildReclaimStoreRejection as error:
                        if (
                            str(error)
                            != _RECLAIM_KERNEL_REJECTION_TEXT
                            or sibling_claim_command.claim_token
                            in str(error)
                            or sibling_claim_command.claim_token
                            in repr(error)
                            or error.__cause__ is not None
                            or error.__context__ is not None
                            or not error.__suppress_context__
                        ):
                            raise ValueError(
                                "the V3-06S before-lease reclaim "
                                "rejection was not fixed and redacted"
                            ) from None
                    else:
                        raise ValueError(
                            "the V3-06S before-lease reclaim "
                            "unexpectedly succeeded"
                        ) from None
                    if _projection_state() != before_early_reclaim:
                        raise ValueError(
                            "the V3-06S rejected before-lease reclaim "
                            "changed any durable fact"
                        ) from None
                    # The durable anchored event chain proves no START
                    # ever occurred before the recovery: the named
                    # child's complete chain is exactly the one claim.
                    sibling_chain_after_claim = (
                        store.job_repository().events(sibling_id)
                    )
                    if (
                        len(sibling_chain_after_claim) != 1
                        or sibling_chain_after_claim[0].command.kind
                        is not JobTransitionKind.CLAIM
                        or any(
                            event.command.kind is JobTransitionKind.START
                            for event in sibling_chain_after_claim
                        )
                    ):
                        raise ValueError(
                            "the V3-06S reclaim source chain is not "
                            "the one never-STARTed claim"
                        ) from None
                    # The one exact D4C7B reclaim at equality with the
                    # old lease expiry — the first reclaimable moment —
                    # with a legal rotated token and fresh lease.
                    sibling_reclaim_at = sibling_lease_until
                    sibling_reclaimed_lease_until = (
                        sibling_initial.scheduled_at
                        + sibling_span * 3 / 4
                    )
                    sibling_reclaim_command = SidecarChildReclaimCommand(
                        child_job_id=sibling_id,
                        idempotency_key="v3-06s-reclaim-ordinal-2",
                        expected_attempt_count=1,
                        occurred_at=sibling_reclaim_at,
                        lease_owner="v3-06s-synthetic-owner",
                        claim_token=(
                            "v3-06s-rotated-reclaim-capability"
                        ),
                        lease_until=sibling_reclaimed_lease_until,
                    )
                    sibling_reclaimed = reclaim_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        sibling_reclaim_command,
                    )
                    if (
                        sibling_reclaimed.disposition
                        is not SidecarChildReclaimDisposition.RECLAIMED
                        or sibling_reclaimed.child_job_id != sibling_id
                        or sibling_reclaimed.occurrence_id
                        != registration_policy.occurrence_id
                        or sibling_reclaimed.result.prior_status.value
                        != "claimed"
                        or sibling_reclaimed.result.result_status.value
                        != "claimed"
                        or sibling_reclaimed.result.prior_attempt_count
                        != 1
                        or (
                            sibling_reclaimed.result.result_attempt_count
                            != 2
                        )
                        or sibling_reclaimed.result.job.attempt_count != 2
                        or sibling_reclaimed.result.job.claim_token
                        != sibling_reclaim_command.claim_token
                        or sibling_reclaimed.result.job.claim_token
                        == sibling_claim_command.claim_token
                        or sibling_reclaimed.result.job.lease_until
                        != sibling_reclaimed_lease_until
                        or sibling_reclaimed.result.job.started_at
                        is not None
                    ):
                        raise ValueError(
                            "the V3-06S D4C7B reclaim did not rotate "
                            "the lease of the never-STARTed claimed "
                            "child exactly once"
                        ) from None
                    post_reclaim_state = _projection_state()
                    _assert_prestart_step_isolated(
                        before_early_reclaim,
                        post_reclaim_state,
                        sibling_id,
                        1,
                    )
                    if _registration_counts() != (
                        3,
                        counts_before_partial[1] + 4,
                        2,
                    ):
                        raise ValueError(
                            "the V3-06S reclaim did not append exactly "
                            "one transition event"
                        ) from None
                    sibling_reclaim_replayed = reclaim_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        sibling_reclaim_command,
                    )
                    if (
                        sibling_reclaim_replayed.disposition
                        is not SidecarChildReclaimDisposition.EXACT_REPLAY
                        or sibling_reclaim_replayed.result
                        != sibling_reclaimed.result
                        or _projection_state() != post_reclaim_state
                        or store.job_repository().get(sibling_id)
                        != sibling_reclaimed.result.job
                    ):
                        raise ValueError(
                            "the V3-06S exact reclaim replay was not "
                            "the read-only original result"
                        ) from None
                    # The zero-write expire boundary rejection: one
                    # instant strictly before the hard deadline never
                    # expires the child, with the fixed value-free
                    # before-deadline outcome.
                    sibling_early_expire = SidecarChildExpireCommand(
                        child_job_id=sibling_id,
                        idempotency_key="v3-06s-expire-before-deadline",
                        occurred_at=(
                            sibling_initial.deadline_at
                            - _prestart_timedelta(microseconds=1)
                        ),
                    )
                    before_early_expire = _projection_state()
                    try:
                        expire_sidecar_child_job(
                            store,
                            publication_root,
                            completion_result,
                            occurrence.parent_job,
                            registration_policy,
                            sibling_early_expire,
                        )
                    except SidecarChildExpireStoreRejection as error:
                        if (
                            str(error)
                            != _EXPIRE_BEFORE_DEADLINE_TEXT
                            or sibling_reclaim_command.claim_token
                            in str(error)
                            or sibling_reclaim_command.claim_token
                            in repr(error)
                            or error.__cause__ is not None
                            or error.__context__ is not None
                            or not error.__suppress_context__
                        ):
                            raise ValueError(
                                "the V3-06S before-deadline expire "
                                "rejection was not fixed and redacted"
                            ) from None
                    else:
                        raise ValueError(
                            "the V3-06S before-deadline expire "
                            "unexpectedly succeeded"
                        ) from None
                    if _projection_state() != before_early_expire:
                        raise ValueError(
                            "the V3-06S rejected before-deadline "
                            "expire changed any durable fact"
                        ) from None
                    # The still-never-STARTed CLAIMED child through the
                    # one public D4C7C entry at exact hard-deadline
                    # equality — the first expirable moment.
                    sibling_expire_at = sibling_initial.deadline_at
                    sibling_expire_command = SidecarChildExpireCommand(
                        child_job_id=sibling_id,
                        idempotency_key="v3-06s-expire-ordinal-2",
                        occurred_at=sibling_expire_at,
                    )
                    sibling_chain_before_expire = (
                        store.job_repository().events(sibling_id)
                    )
                    if (
                        len(sibling_chain_before_expire) != 2
                        or [
                            event.command.kind
                            for event in sibling_chain_before_expire
                        ]
                        != [
                            JobTransitionKind.CLAIM,
                            JobTransitionKind.RECLAIM,
                        ]
                    ):
                        raise ValueError(
                            "the V3-06S expire source chain is not "
                            "the never-STARTed claim and reclaim"
                        ) from None
                    sibling_expired = expire_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        sibling_expire_command,
                    )
                    if (
                        sibling_expired.disposition
                        is not SidecarChildExpireDisposition.EXPIRED
                        or sibling_expired.child_job_id != sibling_id
                        or sibling_expired.occurrence_id
                        != registration_policy.occurrence_id
                        or sibling_expired.result.prior_status.value
                        != "claimed"
                        or sibling_expired.result.result_status.value
                        != "expired"
                        or sibling_expired.result.prior_attempt_count
                        != 2
                        or sibling_expired.result.result_attempt_count
                        != 2
                        or sibling_expired.result.job.attempt_count != 2
                        or sibling_expired.result.job.lease_owner
                        is not None
                        or sibling_expired.result.job.claim_token
                        is not None
                        or sibling_expired.result.job.lease_until
                        is not None
                        or sibling_expired.result.job.completed_at
                        != sibling_expire_at
                        or sibling_expired.result.job.started_at
                        is not None
                        or sibling_expired.result.job.runtime_ref
                        is not None
                        or sibling_expired.result.job.output_ref
                        is not None
                        or sibling_expired.result.job.error_classification
                        != ErrorClassification(
                            error_class=ErrorClass.DEADLINE_EXPIRED,
                            error_scope=ErrorScope.TASK,
                        )
                    ):
                        raise ValueError(
                            "the V3-06S D4C7C expire did not produce "
                            "the fixed TASK deadline-expired result "
                            "with the cleared lease"
                        ) from None
                    post_expire_state = _projection_state()
                    _assert_prestart_step_isolated(
                        before_early_expire,
                        post_expire_state,
                        sibling_id,
                        1,
                    )
                    if _registration_counts() != (
                        3,
                        counts_before_partial[1] + 5,
                        2,
                    ):
                        raise ValueError(
                            "the V3-06S expire did not append exactly "
                            "one transition event"
                        ) from None
                    sibling_expire_replayed = expire_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        sibling_expire_command,
                    )
                    if (
                        sibling_expire_replayed.disposition
                        is not SidecarChildExpireDisposition.EXACT_REPLAY
                        or sibling_expire_replayed.result
                        != sibling_expired.result
                        or _projection_state() != post_expire_state
                        or store.job_repository().get(sibling_id)
                        != sibling_expired.result.job
                    ):
                        raise ValueError(
                            "the V3-06S exact expire replay was not "
                            "the byte-identical read-only result"
                        ) from None
                    # The persistent event sequence and order of the
                    # whole branch: claim, reclaim, expire — never a
                    # START — with the final projection exactly the
                    # expired receipt's job, while the selected
                    # RUNNING child and every other fact of the scene
                    # compare equal to the branch's entry baseline.
                    sibling_final_chain = store.job_repository().events(
                        sibling_id
                    )
                    if (
                        len(sibling_final_chain) != 3
                        or [
                            event.command.kind
                            for event in sibling_final_chain
                        ]
                        != [
                            JobTransitionKind.CLAIM,
                            JobTransitionKind.RECLAIM,
                            JobTransitionKind.EXPIRE,
                        ]
                        or sibling_final_chain[2].result
                        != sibling_expired.result
                        or any(
                            event.command.kind is JobTransitionKind.START
                            for event in sibling_final_chain
                        )
                    ):
                        raise ValueError(
                            "the V3-06S final chain is not the exact "
                            "claim, reclaim, expire order"
                        ) from None
                    _assert_prestart_step_isolated(
                        prestart_baseline,
                        _projection_state(),
                        sibling_id,
                        3,
                    )
                    if (
                        _projection_state()[4] != started.result.job
                        or len(_projection_state()[3].checkpoints) != 4
                        or prestart_port_calls
                        != (
                            stub_provider.spawn_calls,
                            second_stub.spawn_calls,
                            tuple(completion_source.calls),
                            completion_source.append_calls,
                            tuple(replay_source.calls),
                            replay_source.append_calls,
                        )
                    ):
                        raise ValueError(
                            "the V3-06S branch changed the selected "
                            "RUNNING child, the checkpoint prefix, or "
                            "performed any additional port or provider "
                            "call"
                        ) from None
                    # V3-06X: continue the same registered-child scene
                    # only after the frozen 06R/06S assertions have
                    # completed. D4C6B observes the genuine START head
                    # once; its immutable observation is never passed
                    # to D4C7A or any consumer. The unchanged D4C7A seam
                    # receives only the selected RUNNING child's exact
                    # current lease coordinates and a fixed legal
                    # extension, then the identical request replays
                    # without writes. A request exactly at the new
                    # lease expiry is the controlled typed zero-write
                    # failure. The strict chain reader proves the new
                    # persistent event head differs while the original
                    # observation remains unchanged. All proof values,
                    # lease coordinates, tokens, and fingerprints stay
                    # inside this process.
                    from trader.application.sidecar_child_chain_proof import (
                        prove_sidecar_child_job_chains,
                    )
                    from trader.application.sidecar_child_renew import (
                        SidecarChildRenewCommand,
                        renew_sidecar_child_job,
                    )
                    from trader.application.sidecar_started_child_binding_capability import (  # noqa: E501
                        mint_started_sidecar_child_binding_capability,
                    )
                    from trader.persistence.errors import (
                        SidecarChildRenewStoreRejection,
                    )
                    from trader.persistence.sidecar_child_renew_store import (
                        SidecarChildRenewDisposition,
                    )

                    selected_id = selected_candidate.child_job_id
                    renew_baseline = _projection_state()
                    minted = mint_started_sidecar_child_binding_capability(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        selected_id,
                    )
                    original_capability = minted.capability
                    if (
                        original_capability.child_job_id != selected_id
                        or original_capability.unit_ordinal != 1
                        or original_capability.transition_event_count != 2
                    ):
                        raise ValueError(
                            "the V3-06X mint did not observe the exact "
                            "selected STARTED child head"
                        ) from None
                    selected_before_renew = store.job_repository().get(
                        selected_id
                    )
                    if (
                        selected_before_renew != started.result.job
                        or selected_before_renew.status.value != "running"
                        or selected_before_renew.attempt_count != 1
                        or selected_before_renew.lease_owner is None
                        or selected_before_renew.claim_token is None
                        or selected_before_renew.lease_until is None
                        or selected_before_renew.started_at is None
                    ):
                        raise ValueError(
                            "the V3-06X renewal source is not the exact "
                            "leased RUNNING child"
                        ) from None
                    renew_at = selected_before_renew.started_at + (
                        selected_before_renew.lease_until
                        - selected_before_renew.started_at
                    ) / 2
                    renewed_lease_until = (
                        selected_before_renew.lease_until
                        + (
                            selected_before_renew.deadline_at
                            - selected_before_renew.lease_until
                        )
                        / 2
                    )
                    renew_command = SidecarChildRenewCommand(
                        child_job_id=selected_id,
                        idempotency_key="v3-06x-renew-ordinal-1",
                        expected_attempt_count=(
                            selected_before_renew.attempt_count
                        ),
                        occurred_at=renew_at,
                        lease_owner=selected_before_renew.lease_owner,
                        claim_token=selected_before_renew.claim_token,
                        lease_until=renewed_lease_until,
                    )
                    renewed = renew_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        renew_command,
                    )
                    if (
                        renewed.disposition
                        is not SidecarChildRenewDisposition.RENEWED
                        or renewed.child_job_id != selected_id
                        or renewed.result.prior_status.value != "running"
                        or renewed.result.result_status.value != "running"
                        or renewed.result.prior_attempt_count != 1
                        or renewed.result.result_attempt_count != 1
                        or renewed.result.job.status.value != "running"
                        or renewed.result.job.attempt_count != 1
                        or renewed.result.job.lease_owner
                        != selected_before_renew.lease_owner
                        or renewed.result.job.claim_token
                        != selected_before_renew.claim_token
                        or renewed.result.job.started_at
                        != selected_before_renew.started_at
                        or renewed.result.job.lease_until
                        != renewed_lease_until
                    ):
                        raise ValueError(
                            "the V3-06X renewal changed a frozen child "
                            "field or failed to extend its lease"
                        ) from None
                    renewed_state = _projection_state()
                    _assert_prestart_step_isolated(
                        renew_baseline, renewed_state, selected_id, 1
                    )
                    renewed_replay = renew_sidecar_child_job(
                        store,
                        publication_root,
                        completion_result,
                        occurrence.parent_job,
                        registration_policy,
                        renew_command,
                    )
                    if (
                        renewed_replay.disposition
                        is not SidecarChildRenewDisposition.EXACT_REPLAY
                        or renewed_replay.result != renewed.result
                        or _projection_state() != renewed_state
                    ):
                        raise ValueError(
                            "the V3-06X exact renewal replay wrote or "
                            "changed its recorded result"
                        ) from None
                    expired_at_command = SidecarChildRenewCommand(
                        child_job_id=selected_id,
                        idempotency_key="v3-06x-expiry-equality",
                        expected_attempt_count=renewed.result.job.attempt_count,
                        occurred_at=renewed.result.job.lease_until,
                        lease_owner=renewed.result.job.lease_owner,
                        claim_token=renewed.result.job.claim_token,
                        lease_until=(
                            renewed.result.job.lease_until
                            + (
                                renewed.result.job.deadline_at
                                - renewed.result.job.lease_until
                            )
                            / 2
                        ),
                    )
                    try:
                        renew_sidecar_child_job(
                            store,
                            publication_root,
                            completion_result,
                            occurrence.parent_job,
                            registration_policy,
                            expired_at_command,
                        )
                    except SidecarChildRenewStoreRejection as error:
                        rendered = str(error)
                        if (
                            not rendered
                            or selected_before_renew.claim_token in rendered
                            or selected_id in rendered
                            or selected_before_renew.claim_token in repr(error)
                            or error.__cause__ is not None
                            or error.__context__ is not None
                            or not error.__suppress_context__
                        ):
                            raise ValueError(
                                "the V3-06X old-expiry equality rejection "
                                "was not typed and value-free"
                            ) from None
                    else:
                        raise ValueError(
                            "the V3-06X old-expiry equality request "
                            "unexpectedly succeeded"
                        ) from None
                    if _projection_state() != renewed_state:
                        raise ValueError(
                            "the V3-06X rejected expiry-equality "
                            "request changed durable state"
                        ) from None
                    renewed_chain = prove_sidecar_child_job_chains(
                        store.child_job_chain_read_repository(),
                        completion_result,
                    )
                    if (
                        renewed_chain is None
                        or len(renewed_chain.children) != 2
                        or renewed_chain.children[0].unit_ordinal != 1
                        or renewed_chain.children[0].transition_event_count != 3
                        or renewed_chain.children[0].current_status.value
                        != "running"
                        or renewed_chain.children[0].event_head_fingerprint
                        == original_capability.event_head_fingerprint
                        or original_capability.event_head_fingerprint
                        != minted.capability.event_head_fingerprint
                        or original_capability.transition_event_count != 2
                        or len(store.job_repository().events(selected_id)) != 3
                        or store.job_repository().events(selected_id)[-1].command.kind
                        is not JobTransitionKind.RENEW
                    ):
                        raise ValueError(
                            "the V3-06X strict chain did not prove one "
                            "new RENEW head while retaining the old "
                            "immutable observation"
                        ) from None
                    _assert_prestart_step_isolated(
                        renew_baseline, _projection_state(), selected_id, 1
                    )
                    if prestart_port_calls != (
                        stub_provider.spawn_calls,
                        second_stub.spawn_calls,
                        tuple(completion_source.calls),
                        completion_source.append_calls,
                        tuple(replay_source.calls),
                        replay_source.append_calls,
                    ):
                        raise ValueError(
                            "the V3-06X fixture proof invoked an extra "
                            "provider or source port"
                        ) from None
                    # V3-06T: one additive same-process read-only durable
                    # sidecar audit step at the very end of this exact
                    # lifecycle, after all the 06S synthetic writes. The
                    # existing strictly read-only e1d/e1e2 full-batch
                    # composition — the one unchanged public
                    # ``audit_sidecar_prepare_spawn_evidence_full_batch``
                    # entry — is called with exactly three arguments: this
                    # run's already-legally-open isolated store's narrow
                    # public prepare/spawn audit read port (the one
                    # ``CandidateStore.prepare_spawn_audit_read_repository``
                    # accessor sharing the connection ``open`` already
                    # validated; no second open, no initialization, no
                    # migration), the occurrence id, and this branch's
                    # already-initialized private publication root. No old
                    # C4C2 capability, business object, copied evidence,
                    # claimed proof, or caller expectation is passed. The
                    # composition re-derives the complete e1d scene —
                    # occurrence, four-checkpoint prefix, manifest, both
                    # spawn/provider facts, the complete binding batch, and
                    # both children's current chains — from that one read
                    # view alone and then verifies both derived units'
                    # full publication chains beneath the root in
                    # ascending ordinal order. This is same-process proof
                    # and is documented as such: the task process that
                    # performed every write of this lifecycle is still
                    # alive, and the later independent post-exit reader
                    # below verifies only the corresponding durable facts
                    # on its own — it never runs this composition. Every
                    # observation value stays inside this task process;
                    # only the one fixed classification below crosses the
                    # Prefect result boundary.
                    from trader.application.sidecar_prepare_spawn_audit import (  # noqa: E501
                        SidecarPrepareSpawnAuditClassification,
                        audit_sidecar_prepare_spawn_evidence_full_batch,  # noqa: E501
                    )

                    _frozen_full_batch_classification = (
                        SidecarPrepareSpawnAuditClassification.FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC  # noqa: E501
                    )
                    durable_audit_baseline = _projection_state()
                    durable_audit_port_calls = (
                        stub_provider.spawn_calls,
                        second_stub.spawn_calls,
                        tuple(completion_source.calls),
                        completion_source.append_calls,
                        tuple(replay_source.calls),
                        replay_source.append_calls,
                    )

                    def _durable_audit_publication_state():
                        # The authorization-file state observer of the
                        # complete two-unit batch: for each derived unit
                        # digest the three exact protocol leaf names alone
                        # (canonical content, ownership intent, durable
                        # commit), each opened read-only no-follow with
                        # bytes, private mode, link count, and OS file
                        # identity taken from the same pinned descriptor —
                        # never a directory enumeration — plus the root's
                        # verified record identity. The observer reads
                        # only; it is compared for exact equality across
                        # the audit call below.
                        observed = {}
                        for content in (
                            published_content,
                            other_content,
                        ):
                            shard = (
                                publication_root
                                / "child-inputs"
                                / "sha256"
                                / content.sha256[:2]
                            )
                            for leaf_name in (
                                content.sha256 + ".json",
                                "."
                                + content.sha256
                                + ".publication-intent.v1.json",
                                "."
                                + content.sha256
                                + ".publication-commit.v1.json",
                            ):
                                descriptor = os.open(
                                    shard / leaf_name,
                                    os.O_RDONLY
                                    | getattr(os, "O_NOFOLLOW", 0)
                                    | getattr(os, "O_BINARY", 0),
                                )
                                try:
                                    info = os.fstat(descriptor)
                                    data = b""
                                    while True:
                                        chunk = os.read(descriptor, 65536)
                                        if not chunk:
                                            break
                                        data += chunk
                                finally:
                                    os.close(descriptor)
                                observed[leaf_name] = (
                                    data,
                                    stat.S_IMODE(info.st_mode),
                                    info.st_nlink,
                                    format(info.st_dev, "x"),
                                    format(info.st_ino, "x"),
                                )
                        observed["root_identity"] = (
                            verify_sidecar_child_input_content_root(
                                publication_root
                            )
                        )
                        return observed

                    durable_audit_authorization_before = (
                        _durable_audit_publication_state()
                    )
                    durable_audit_observation = (
                        audit_sidecar_prepare_spawn_evidence_full_batch(
                            store.prepare_spawn_audit_read_repository(),
                            request["occurrence_id"],
                            publication_root,
                        )
                    )
                    durable_audit_chains = (
                        durable_audit_observation.child_chains
                    )
                    if (
                        durable_audit_observation.classification
                        is not _frozen_full_batch_classification
                        or durable_audit_observation.occurrence_id
                        != request["occurrence_id"]
                        or durable_audit_observation.checkpoint_head_sequence
                        != 4
                        or durable_audit_observation.expected_task_count != 2
                        or type(durable_audit_observation.expected_task_ids)
                        is not tuple
                        or len(durable_audit_observation.expected_task_ids)
                        != 2
                        or len(
                            set(durable_audit_observation.expected_task_ids)
                        )
                        != 2
                        or durable_audit_observation.observed_spawn_unit_count
                        != 2
                        or durable_audit_observation.parent_status.value
                        != "running"
                        or durable_audit_observation.parent_attempt_count
                        != 1
                        or durable_audit_observation.parent_lease_owner
                        is None
                        or durable_audit_observation.parent_lease_until
                        is None
                        or durable_audit_observation.selected_unit_ordinal
                        is not None
                        or durable_audit_chains is None
                        or [
                            chain.unit_ordinal
                            for chain in durable_audit_chains
                        ]
                        != [1, 2]
                        # The one RUNNING child of the 06P claim/START:
                        # its audited current projection is exactly the
                        # durable row this branch's baseline pinned.
                        or durable_audit_chains[0].current_status.value
                        != "running"
                        or durable_audit_chains[0].attempt_count != 1
                        or durable_audit_chains[0].transition_event_count
                        != 3
                        or durable_audit_chains[0].lease_owner
                        != started.result.job.lease_owner
                        or durable_audit_chains[0].lease_until
                        != renewed.result.job.lease_until
                        # The one never-STARTed EXPIRED child of the 06S
                        # recovery: its audited current projection is
                        # exactly the cleared durable final status.
                        or durable_audit_chains[1].current_status.value
                        != "expired"
                        or durable_audit_chains[1].attempt_count != 2
                        or durable_audit_chains[1].transition_event_count
                        != 3
                        or durable_audit_chains[1].lease_owner is not None
                        or durable_audit_chains[1].lease_until is not None
                        or any(
                            type(chain.event_head_fingerprint) is not str
                            or len(chain.event_head_fingerprint) != 64
                            or not set(chain.event_head_fingerprint)
                            <= _LOWERCASE_HEX
                            for chain in durable_audit_chains
                        )
                        or durable_audit_chains[0].event_head_fingerprint
                        == durable_audit_chains[1].event_head_fingerprint
                    ):
                        raise ValueError(
                            "the V3-06T full-batch durable audit did not "
                            "re-verify the exact final structure of this "
                            "lifecycle"
                        ) from None
                    if (
                        _durable_audit_publication_state()
                        != durable_audit_authorization_before
                    ):
                        raise ValueError(
                            "the V3-06T full-batch durable audit changed "
                            "any authorization file or the root identity"
                        ) from None
                    if (
                        _projection_state() != durable_audit_baseline
                        or durable_audit_port_calls
                        != (
                            stub_provider.spawn_calls,
                            second_stub.spawn_calls,
                            tuple(completion_source.calls),
                            completion_source.append_calls,
                            tuple(replay_source.calls),
                            replay_source.append_calls,
                        )
                    ):
                        raise ValueError(
                            "the V3-06T full-batch durable audit mutated "
                            "any durable row or performed any additional "
                            "port or provider call"
                        ) from None
                    durable_audit_classification = (
                        SPAWN_COMPLETION_DURABLE_FULL_BATCH_AUDIT_VERIFIED
                    )
                    child_registration_observation = (
                        "registered",
                        "exact_replay",
                        registration.children[0].identity.job_id,
                        registration.children[1].identity.job_id,
                        "claimed",
                        "exact_replay",
                        "rejected",
                        "started",
                        "exact_replay",
                        "projected",
                        "rejected",
                        "proved",
                        "claimed",
                        "exact_replay",
                        "rejected",
                        "reclaimed",
                        "exact_replay",
                        "rejected",
                        "expired",
                        "exact_replay",
                        durable_audit_classification,
                        "observed",
                        "renewed",
                        "exact_replay",
                        "rejected",
                        renewed_chain.children[0].transition_event_count,
                    )

                # The publication steps add no port call through either
                # C4C2 counting source and no provider call. The
                # four-row prefix, committed sequence-4 record, and
                # parent facts stay unchanged. The combined 06O/06P path
                # has only the fixed selected child's claim and START;
                # it adds no sequence-5 parent effect. The additive
                # 06Q projection step performs no write of any kind —
                # no job, event, binding, checkpoint, sequence-5, or
                # evidence row and no parent progression — and invokes
                # no Agent, backend, provider, or runtime. The additive
                # 06R boundary proof is equally zero-effect: no
                # evidence, job, event, binding, checkpoint,
                # sequence-5, or parent/child state mutation and no
                # additional port, provider, transport, or runtime
                # invocation, with the frozen time seam restored.
                publication_readback = repository.get(
                    request["occurrence_id"]
                )
                if (
                    publication_readback is None
                    or len(publication_readback.checkpoints) != 4
                    or publication_readback.checkpoints[3]
                    != completion_record
                    or publication_readback.parent_job
                    != occurrence.parent_job
                    or publication_readback.parent_job_fingerprint
                    != occurrence.parent_job_fingerprint
                    or completion_source.calls != expected_completion_reads
                    or completion_source.append_calls != 1
                    or replay_source.calls != expected_completion_reads
                    or replay_source.append_calls != 0
                    or stub_provider.spawn_calls != 1
                    or second_stub.spawn_calls != 1
                ):
                    raise ValueError(
                        "the V3-06N publication changed any durable "
                        "fact or performed any additional port or "
                        "provider call"
                    ) from None
                input_publication_classification = (
                    SPAWN_COMPLETION_INPUT_PUBLICATION_PUBLISHED
                )
            if request["port_mode"] in (
                PORT_MODE_SPAWN_COMPLETION_PROJECTION,
                PORT_MODE_SPAWN_COMPLETION_PROJECTION_REJECTED,
                PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY,
                PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED,
            ):
                # The additive V3-06L child-job-spec projection step:
                # the same in-process genuine current-parent-fenced
                # sequence-4 COMMITTED result — or the typed zero-write
                # blocked result of the exact mixed inventory — goes
                # straight to the unchanged real c4d1 pure projector.
                # One separate in-memory counter counts the projector
                # calls as evidence deliberately distinct from the two
                # C4C2 counting ports that count complete_spawn's own
                # port IO, and no further spawn of any kind is
                # performed to simulate the replay: the projector
                # consumes the exact ORIGINAL completion and replay
                # result objects the C4C2 calls above returned. The
                # c4d1 projector import is deliberately branch-local:
                # only the two 06L projection modes load the C4D1
                # dependency; every earlier mode of this boundary
                # keeps its exact unchanged import closure.
                from trader.application.sidecar_child_job_spec import (
                    SIDECAR_CHILD_JOB_SPEC_ID_PREFIX,
                    SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX,
                    SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX,
                    SIDECAR_CHILD_JOB_TYPE,
                    SidecarChildJobSpec,
                    SidecarChildJobSpecRejection,
                    project_sidecar_child_job_specs,
                )

                envelope_policy_classification = None
                envelope_policy_first_job_id = None
                envelope_policy_second_job_id = None
                envelope_policy_fingerprint = None
                if request["port_mode"] in (
                    PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY,
                    PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED,
                ):
                    # V3-06M adds only the existing pure d4c1 policy over
                    # the exact same genuine completion/replay objects.
                    # Its full proof, candidates and canonical bytes remain
                    # in this process; only fixed classification, safe
                    # synthetic IDs and the content fingerprint cross the
                    # Prefect result boundary.
                    import hashlib
                    import json
                    from dataclasses import replace
                    from datetime import UTC, timedelta

                    from trader.application.sidecar_child_envelope_policy import (
                        SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
                        SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
                        SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION,
                        SIDECAR_CHILD_ENVELOPE_POLICY_KEY,
                        SidecarChildEnvelopePolicyRejection,
                        SidecarChildEnvelopePublicationLabel,
                        derive_sidecar_child_envelope_policy,
                    )

                    policy_calls = 0
                    if accepted_completion_mode:
                        policy_specs = project_sidecar_child_job_specs(
                            completion_result
                        )
                        policy = derive_sidecar_child_envelope_policy(
                            completion_result, occurrence.parent_job
                        )
                        policy_calls += 1
                        replay_policy = derive_sidecar_child_envelope_policy(
                            replay_result, occurrence.parent_job
                        )
                        policy_calls += 1
                        if (
                            policy != replay_policy
                            or policy.proof.payload != replay_policy.proof.payload
                            or policy.proof.sha256 != replay_policy.proof.sha256
                            or policy.policy_key != SIDECAR_CHILD_ENVELOPE_POLICY_KEY
                            or policy.policy_version
                            != SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION
                            or policy.batch_unit_count != 2
                            or len(policy.candidates) != 2
                            or policy.input_publication
                            is not SidecarChildEnvelopePublicationLabel.UNVERIFIED
                        ):
                            raise ValueError(
                                "the V3-06M policy replay or fixed source-bound "
                                "batch changed"
                            ) from None
                        expected_recorded_at = completion_record.recorded_at.astimezone(
                            UTC
                        )
                        expected_boundary = expected_recorded_at.replace(
                            hour=12 if expected_recorded_at.hour < 12 else 0,
                            minute=0,
                            second=0,
                            microsecond=0,
                        )
                        if expected_boundary <= expected_recorded_at:
                            expected_boundary += timedelta(days=1)
                        expected_deadline = min(
                            expected_boundary, occurrence.parent_job.deadline_at
                        )
                        if (
                            policy.recorded_at != expected_recorded_at
                            or policy.deadline_at != expected_deadline
                            or policy.parent_deadline_at
                            != occurrence.parent_job.deadline_at
                        ):
                            raise ValueError(
                                "the V3-06M policy time derivation does not bind "
                                "sequence-4 and the exact parent cap"
                            ) from None
                        for ordinal, (candidate, spec, proof) in enumerate(
                            zip(
                                policy.candidates,
                                policy_specs,
                                (effect_proof, second_effect_proof),
                            ),
                            start=1,
                        ):
                            input_payload = json.loads(
                                candidate.input_payload.payload.decode("utf-8")
                            )
                            if type(input_payload) is not dict:
                                raise ValueError(
                                    "the V3-06M D3B input payload is not an object"
                                ) from None
                            snapshot_payload = json.loads(
                                candidate.snapshot_payload.payload.decode("utf-8")
                            )
                            if (
                                candidate.unit_ordinal != ordinal
                                or candidate.unit_id != spec.unit.unit_id
                                or candidate.spec_id != spec.spec_id
                                or candidate.spec_fingerprint != spec.spec_fingerprint
                                or candidate.proof_id != proof.proof_id
                                or candidate.proof_fingerprint
                                != proof.proof_fingerprint
                                or candidate.child_job_id != spec.job_identity.job_id
                                or candidate.accepted_external_handle
                                != spec.accepted_external_handle
                                or candidate.occurrence_id != request["occurrence_id"]
                                or candidate.policy_key
                                != SIDECAR_CHILD_ENVELOPE_POLICY_KEY
                                or candidate.policy_version
                                != SIDECAR_CHILD_ENVELOPE_POLICY_CONTRACT_VERSION
                                or candidate.created_at != expected_recorded_at
                                or candidate.scheduled_at != expected_recorded_at
                                or candidate.deadline_at != expected_deadline
                                or candidate.attempt_count
                                != SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT
                                or candidate.max_attempts
                                != SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS
                                or candidate.input_publication
                                is not SidecarChildEnvelopePublicationLabel.UNVERIFIED
                                or candidate.input_ref
                                != "v3://child-inputs/sha256:" + candidate.input_hash
                                or candidate.input_payload.sha256
                                != candidate.input_hash
                                or hashlib.sha256(
                                    candidate.input_payload.payload
                                ).hexdigest()
                                != candidate.input_hash
                                or input_payload.get("accepted_external_handle")
                                != candidate.accepted_external_handle
                                or input_payload.get("unit", {}).get("unit_id")
                                != candidate.unit_id
                                or input_payload.get("unit", {}).get("ordinal")
                                != candidate.unit_ordinal
                                or snapshot_payload.get("identity", {}).get("job_id")
                                != candidate.child_job_id
                                or snapshot_payload.get("input_ref")
                                != candidate.input_ref
                                or snapshot_payload.get("input_hash")
                                != candidate.input_hash
                                or snapshot_payload.get("created_at")
                                != expected_recorded_at.isoformat()
                                or snapshot_payload.get("scheduled_at")
                                != expected_recorded_at.isoformat()
                                or snapshot_payload.get("deadline_at")
                                != expected_deadline.isoformat()
                                or snapshot_payload.get("attempt_count")
                                != SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT
                                or snapshot_payload.get("max_attempts")
                                != SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS
                            ):
                                raise ValueError(
                                    "the V3-06M child envelope is not bound "
                                    "one-to-one to its descriptor-ordered "
                                    "D3B source"
                                ) from None
                        if (
                            policy.candidates[0].child_job_id
                            == policy.candidates[1].child_job_id
                            or policy.candidates[0].input_ref
                            == policy.candidates[1].input_ref
                            or policy.candidates[0].input_hash
                            == policy.candidates[1].input_hash
                        ):
                            raise ValueError(
                                "the V3-06M two unit candidates are not distinct"
                            ) from None
                        envelope_policy_classification = (
                            SPAWN_COMPLETION_ENVELOPE_POLICY_DERIVED
                        )
                        envelope_policy_first_job_id = policy.candidates[0].child_job_id
                        envelope_policy_second_job_id = (
                            policy.candidates[1].child_job_id
                        )
                        envelope_policy_fingerprint = policy.proof.sha256

                        readback_before_rejection = repository.get(
                            request["occurrence_id"]
                        )
                        if (
                            readback_before_rejection is None
                            or readback_before_rejection.parent_job
                            != occurrence.parent_job
                            or len(readback_before_rejection.checkpoints) != 4
                            or readback_before_rejection.checkpoints[3]
                            != completion_record
                        ):
                            raise ValueError(
                                "the V3-06M parent-mismatch pre-readback "
                                "does not retain the exact prefix-4 source"
                            ) from None
                        mismatched_parent = replace(
                            occurrence.parent_job,
                            identity=replace(
                                occurrence.parent_job.identity,
                                subject_id="v3-06m-mismatched-parent",
                            ),
                        )
                        if (
                            type(mismatched_parent) is not type(
                                occurrence.parent_job
                            )
                            or mismatched_parent == occurrence.parent_job
                            or mismatched_parent.identity.subject_type
                            is not occurrence.parent_job.identity.subject_type
                            or mismatched_parent.identity.job_type
                            != occurrence.parent_job.identity.job_type
                        ):
                            raise ValueError(
                                "the V3-06M rejection parent is not a distinct "
                                "constructor-valid immutable snapshot"
                            ) from None
                        policy_calls += 1
                        try:
                            derive_sidecar_child_envelope_policy(
                                completion_result, mismatched_parent
                            )
                        except SidecarChildEnvelopePolicyRejection as error:
                            if (
                                str(error)
                                != (
                                    SPAWN_COMPLETION_ENVELOPE_POLICY_PARENT_REJECTION_TEXT
                                )
                                or error.__cause__ is not None
                            ):
                                raise
                        else:
                            raise ValueError(
                                "the V3-06M mismatched parent unexpectedly "
                                "derived child candidates"
                            ) from None
                        if policy_calls != 3:
                            raise ValueError(
                                "the V3-06M policy did not count its two "
                                "source derivations and one parent rejection"
                            ) from None
                        readback_after_rejection = repository.get(
                            request["occurrence_id"]
                        )
                        if readback_after_rejection != readback_before_rejection:
                            raise ValueError(
                                "the V3-06M rejected parent source changed "
                                "the durable parent/checkpoint facts"
                            ) from None
                projector_calls = 0
                if accepted_completion_mode:
                    specs = project_sidecar_child_job_specs(
                        completion_result
                    )
                    projector_calls += 1
                    replay_specs = project_sidecar_child_job_specs(
                        replay_result
                    )
                    projector_calls += 1
                    if (
                        type(specs) is not tuple
                        or len(specs) != 2
                        or replay_specs != specs
                        or any(
                            type(spec) is not SidecarChildJobSpec
                            for spec in specs
                        )
                        or projector_calls != 2
                    ):
                        raise ValueError(
                            "the V3-06L projection is not the exact "
                            "two ordered specifications with its "
                            "identical same-request replay"
                        ) from None
                    first_spec, second_spec = specs
                    if (
                        first_spec.unit
                        is not result.descriptor.spawn_units[0]
                        or second_spec.unit
                        is not result.descriptor.spawn_units[1]
                        or first_spec.unit.unit_id
                        != durable_spawn_attempt.request.unit_id
                        or second_spec.unit.unit_id
                        != durable_second_attempt.request.unit_id
                        or first_spec.unit.ordinal != 1
                        or second_spec.unit.ordinal != 2
                    ):
                        raise ValueError(
                            "the V3-06L projected units are not the "
                            "exact canonical ordered descriptor units"
                        ) from None
                    hex64 = set("0123456789abcdef")

                    def _derived_identity_ok(value, prefix):
                        return (
                            type(value) is str
                            and value.startswith(prefix)
                            and len(value) == len(prefix) + 64
                            and set(value[len(prefix):]) <= hex64
                        )

                    for spec, proof in (
                        (first_spec, effect_proof),
                        (second_spec, second_effect_proof),
                    ):
                        if (
                            spec.occurrence_id
                            != request["occurrence_id"]
                            or spec.checkpoint != completion_record
                            or spec.parent_job_identity
                            != occurrence.parent_job.identity
                            or spec.parent_job_fingerprint
                            != occurrence.parent_job_fingerprint
                            or spec.descriptor_id
                            != result.descriptor.descriptor_id
                            or spec.descriptor_fingerprint
                            != result.descriptor.descriptor_fingerprint
                            or spec.inventory_id != inventory.inventory_id
                            or spec.inventory_fingerprint
                            != inventory.inventory_fingerprint
                            or spec.proof_id != proof.proof_id
                            or spec.proof_fingerprint
                            != proof.proof_fingerprint
                            or spec.job_identity.job_type
                            != SIDECAR_CHILD_JOB_TYPE
                            or spec.job_identity.subject_id
                            != request["occurrence_id"]
                            or not _derived_identity_ok(
                                spec.job_identity.job_id,
                                SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX,
                            )
                            or not _derived_identity_ok(
                                spec.job_identity.idempotency_key,
                                SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX,
                            )
                            or not _derived_identity_ok(
                                spec.spec_id,
                                SIDECAR_CHILD_JOB_SPEC_ID_PREFIX,
                            )
                        ):
                            raise ValueError(
                                "the V3-06L projected specification "
                                "does not bind the exact occurrence, "
                                "descriptor, inventory, proof, "
                                "checkpoint, or prospective identity "
                                "relation"
                            ) from None
                    if (
                        first_spec.accepted_external_handle
                        != _SPAWN_PROVIDER_OUTCOME_EXTERNAL_HANDLE
                        or second_spec.accepted_external_handle
                        != _SPAWN_COMPLETION_SECOND_EXTERNAL_HANDLE
                        or first_spec.accepted_external_handle
                        == second_spec.accepted_external_handle
                        or first_spec.job_identity.job_id
                        == second_spec.job_identity.job_id
                        or first_spec.job_identity.idempotency_key
                        == second_spec.job_identity.idempotency_key
                        or first_spec.spec_id == second_spec.spec_id
                        or first_spec.spec_fingerprint
                        == second_spec.spec_fingerprint
                    ):
                        raise ValueError(
                            "the V3-06L projected identities are not "
                            "the two distinct fixed-handle per-unit "
                            "specifications"
                        ) from None
                    # The zero-effect proof: the projector added no
                    # port call through either C4C2 counting source,
                    # no provider call, and no durable change — the
                    # four-row prefix with its committed sequence-4
                    # record, the parent facts, and both unit outcome
                    # rows stay exactly as the C4C2 calls left them,
                    # and no sequence-5 row, job, binding, schedule,
                    # lease, or claim exists anywhere.
                    projection_readback = repository.get(
                        request["occurrence_id"]
                    )
                    if (
                        projection_readback is None
                        or len(projection_readback.checkpoints) != 4
                        or projection_readback.checkpoints[3]
                        != completion_record
                        or projection_readback.parent_job
                        != occurrence.parent_job
                        or projection_readback.parent_job_fingerprint
                        != occurrence.parent_job_fingerprint
                        or repository.get_spawn_provider_outcome(
                            durable_authorization.authorization.authorization_id
                        )
                        != first_outcome_record
                        or repository.get_spawn_provider_outcome(
                            second_authorization.authorization.authorization_id
                        )
                        != second_outcome_record
                        or completion_source.calls
                        != expected_completion_reads
                        or completion_source.append_calls != 1
                        or replay_source.calls != expected_completion_reads
                        or replay_source.append_calls != 0
                        or stub_provider.spawn_calls != 1
                        or second_stub.spawn_calls != 1
                    ):
                        raise ValueError(
                            "the V3-06L projection changed any durable "
                            "fact or performed any additional port or "
                            "provider call"
                        ) from None
                    spawn_completion_projection_classification = (
                        SPAWN_COMPLETION_PROJECTION_PROJECTED
                    )
                    spawn_completion_first_spec_id = first_spec.spec_id
                    spawn_completion_second_spec_id = (
                        second_spec.spec_id
                    )
                else:
                    # The one fail-closed typed rejection: the unchanged
                    # projector alone rejects the typed blocked result
                    # before any specification exists, with the fixed
                    # value-free not-genuine message its genuine
                    # committed-result handoff produces for every
                    # zero-write disposition; no spec, no
                    # port IO, no provider call, and no durable effect
                    # of any kind is added over the blocked prefix-3
                    # scene.
                    try:
                        project_sidecar_child_job_specs(completion_result)
                    except SidecarChildJobSpecRejection as error:
                        if str(error) != (
                            SPAWN_COMPLETION_PROJECTION_REJECTION_TEXT
                        ):
                            raise
                        projector_calls += 1
                    else:
                        raise ValueError(
                            "the V3-06L blocked completion unexpectedly "
                            "projected child job specifications"
                        ) from None
                    blocked_projection_readback = repository.get(
                        request["occurrence_id"]
                    )
                    if (
                        projector_calls != 1
                        or blocked_projection_readback is None
                        or len(blocked_projection_readback.checkpoints)
                        != 3
                        or blocked_projection_readback.parent_job
                        != occurrence.parent_job
                        or blocked_projection_readback.parent_job_fingerprint
                        != occurrence.parent_job_fingerprint
                        or repository.get_spawn_provider_outcome(
                            durable_authorization.authorization.authorization_id
                        )
                        != first_outcome_record
                        or repository.get_spawn_provider_outcome(
                            second_authorization.authorization.authorization_id
                        )
                        != second_outcome_record
                        or completion_source.calls
                        or completion_source.append_calls
                        or stub_provider.spawn_calls != 1
                        or second_stub.spawn_calls != 1
                    ):
                        raise ValueError(
                            "the V3-06L rejected projection changed "
                            "any durable fact or performed any "
                            "additional call"
                        ) from None
                    spawn_completion_projection_classification = (
                        SPAWN_COMPLETION_PROJECTION_NOT_PROJECTED
                    )
        # Fixed successful boundary: the one second executor execution
        # and the one read-only terminal-proof verification both
        # returned without raising, before the finally cleanup below
        # runs (the marker is written only here, never on its raise
        # paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    if child_registration_observation is not None:
        return (
            spawn_completion_disposition,
            (
                spawn_completion_checkpoint_id
                if spawn_completion_checkpoint_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            (
                spawn_completion_fingerprint
                if spawn_completion_fingerprint is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            spawn_completion_inventory_id,
            input_publication_classification,
            _SPAWN_COMPLETION_INPUT_PUBLICATION_ORDINAL,
            *child_registration_observation,
        )
    if input_publication_classification is not None:
        # The additive V3-06N row: the 06K four-field summary plus the
        # one fixed publication classification and the preselected
        # fixed ordinal — never a path, root identity, ref, digest,
        # payload byte, record, handle, or publication id.
        return (
            spawn_completion_disposition,
            (
                spawn_completion_checkpoint_id
                if spawn_completion_checkpoint_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            (
                spawn_completion_fingerprint
                if spawn_completion_fingerprint is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            spawn_completion_inventory_id,
            input_publication_classification,
            _SPAWN_COMPLETION_INPUT_PUBLICATION_ORDINAL,
        )
    if envelope_policy_classification is not None:
        return (
            spawn_completion_disposition,
            (
                spawn_completion_checkpoint_id
                if spawn_completion_checkpoint_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            (
                spawn_completion_fingerprint
                if spawn_completion_fingerprint is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            spawn_completion_inventory_id,
            envelope_policy_classification,
            envelope_policy_first_job_id or SPAWN_COMPLETION_ABSENT_IDENTIFIER,
            envelope_policy_second_job_id or SPAWN_COMPLETION_ABSENT_IDENTIFIER,
            envelope_policy_fingerprint or SPAWN_COMPLETION_ABSENT_IDENTIFIER,
        )
    if terminal_inventory_id is not None:
        return (
            "rejected_units",
            terminal_inventory_id,
            terminal_inventory_unit_ids[0],
            terminal_inventory_authorization_ids[0],
            terminal_inventory_unit_ids[1],
            terminal_inventory_authorization_ids[1],
        )
    if spawn_completion_projection_classification is not None:
        # The additive V3-06L rows: the 06K four-field summary plus
        # the fixed projection classification and the two derived spec
        # ids (the two fixed absent literals on the blocked row, where
        # no specification ever existed).
        return (
            spawn_completion_disposition,
            (
                spawn_completion_checkpoint_id
                if spawn_completion_checkpoint_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            (
                spawn_completion_fingerprint
                if spawn_completion_fingerprint is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            spawn_completion_inventory_id,
            spawn_completion_projection_classification,
            (
                spawn_completion_first_spec_id
                if spawn_completion_first_spec_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            (
                spawn_completion_second_spec_id
                if spawn_completion_second_spec_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
        )
    if spawn_completion_disposition is not None:
        return (
            spawn_completion_disposition,
            (
                spawn_completion_checkpoint_id
                if spawn_completion_checkpoint_id is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            (
                spawn_completion_fingerprint
                if spawn_completion_fingerprint is not None
                else SPAWN_COMPLETION_ABSENT_IDENTIFIER
            ),
            spawn_completion_inventory_id,
        )
    return (
        first_outcome.state,
        SPAWN_PROVIDER_OUTCOME_REPLAYED_CLASSIFICATION,
        durable_spawn_attempt.request.attempt_id,
        durable_spawn_attempt.request.unit_id,
        first_outcome.authorization_id,
        effect_proof.proof_source.value,
        effect_proof.effect_disposition.value,
    )


class _V3_06HFixedUnknownResponseStubProvider(
    _V3_06GFixedResponseStubProvider
):
    """The one narrow in-memory fixed UNKNOWN-response stub provider
    (06H).

    The exact 06G fixed-response stub provider — the inherited
    constructor, fixed genuine ``SidecarSpawnProviderBinding``, and
    in-memory invocation counter all stay unchanged — with exactly one
    overridden fixed response: the one ``spawn`` method returns one
    fixed synthetic ``UNKNOWN`` ``SidecarSpawnProviderEvidence``
    echoing the exact provider request it receives back unchanged at
    the request's own dispatch time with no external handle, so the
    unchanged real C4B2 executor alone normalizes it into exactly one
    immutable ``UNKNOWN/provider_unknown`` outcome fact. There is no
    network, process, credential, filesystem, session, or any other
    external IO anywhere in this class, and no second method, retry,
    status lookup, cancel, or fallback. It is never serialized,
    returned, or rendered outside the one task process that constructs
    it.
    """

    __slots__ = ()

    def spawn(self, request):
        from trader.application.sidecar_spawn_provider_outcome import (
            SidecarSpawnProviderDecision,
            SidecarSpawnProviderEvidence,
        )

        self.spawn_calls += 1
        return SidecarSpawnProviderEvidence(
            request=request,
            decision=SidecarSpawnProviderDecision.UNKNOWN,
            observed_at=request.dispatch_at,
        )


class _V3_06HFixedRejectionReconcileStubPort:
    """The one narrow in-memory reconcile-only fixed-response stub port
    (06H).

    Pure test-fixture wiring around the real c4b3a service: the
    immutable ``binding`` property returns one fixed genuine
    ``SidecarSpawnProviderReconciliationBinding`` value built through
    the real c4b3a persistence module's single-sourced builder over
    the exact same c4b2 provider binding the 06G/06H spawn stubs fix
    (the service rejects any other binding before any query), and the
    one ``reconcile`` method counts its own invocations in one
    in-memory integer and returns one fixed synthetic ``REJECTED``
    ``SidecarSpawnProviderReconciliationEvidence`` — the exact
    canonical reconciliation request it received echoed back
    unchanged, the one fixed rejected decision, and the request's own
    original outcome observation time as the observation time, with
    no external handle. The class deliberately exposes NO ``spawn``
    method and no other method at all: reconciliation is read-only
    provider lookup, and no second spawn attempt, retry, cancel, or
    any other provider mutation can even be expressed through this
    port. There is no network, process, credential, filesystem,
    session, or any other external IO anywhere in this class. It is
    never serialized, returned, or rendered outside the one task
    process that constructs it.
    """

    __slots__ = ("_binding", "reconcile_calls")

    def __init__(self) -> None:
        from trader.persistence.sidecar_spawn_provider_outcome import (
            build_sidecar_spawn_provider_binding,
        )
        from trader.persistence.sidecar_spawn_provider_reconciliation import (
            build_sidecar_spawn_provider_reconciliation_binding,
        )

        self._binding = (
            build_sidecar_spawn_provider_reconciliation_binding(
                spawn_provider_binding=(
                    build_sidecar_spawn_provider_binding(
                        provider_id=(
                            _SPAWN_PROVIDER_OUTCOME_PROVIDER_ID
                        ),
                        adapter_id=_SPAWN_PROVIDER_OUTCOME_ADAPTER_ID,
                    )
                ),
            )
        )
        self.reconcile_calls = 0

    @property
    def binding(self):
        return self._binding

    def reconcile(self, request):
        from trader.application.sidecar_spawn_provider_reconciliation import (
            SidecarSpawnProviderReconciliationDecision,
            SidecarSpawnProviderReconciliationEvidence,
        )

        self.reconcile_calls += 1
        return SidecarSpawnProviderReconciliationEvidence(
            request=request,
            decision=(
                SidecarSpawnProviderReconciliationDecision.REJECTED
            ),
            observed_at=request.original_observed_at,
        )


def _reconcile_spawn_provider_outcome_once(request: dict) -> tuple:
    """The one proof-gated SPAWN provider-reconciliation boundary
    (06H).

    Installs the same three exact namespace-package stubs and proves
    the requested isolated V3 store path lies outside the repository
    checkout before reconstructing only the exact ``CandidateStore``
    named in the test-owned request. Inside the one open store, while
    the task is running and before the store closes, the complete
    genuine prefix-3 → C4B1 ``REQUESTED`` chain the 06F success row
    runs executes first with no Prefect serialization anywhere
    between its steps — the real c3b verifier mints the genuine proof
    over the same narrow read-only source, the real c3c
    ``complete_prepare`` makes exactly one genuine sequence-2 write,
    the strict baseline re-read observes the legal sequence-2 prefix,
    the exact original in-memory completion object goes to the real
    c4a ``issue_spawn_intent``, the strict prefix-3 re-read observes
    the committed sequence-3 row, and the exact original C4A result
    object goes straight to the real c4b1
    ``request_spawn_attempt`` — and then the boundary strictly reads
    back the exact durable ``REQUESTED`` record as the prefix-3
    baseline, failing closed unless the strict ``get_spawn_attempt``
    read equals the record the C4B1 call returned. That exact durable
    record then goes straight into the existing real C4B2 executor —
    the frozen ``ExecuteSidecarSpawnAttempt`` built only from the
    durable record, the request's attempt count, the request's
    parsed leased instant as the one dispatch time, and the request's
    claim token, executed exactly once over the same open store's
    real repository port with the one pure in-memory fixed
    UNKNOWN-response stub provider, whose fresh pre-call
    authorization invokes the stub exactly once and leaves the
    executor alone appending exactly one immutable ``UNKNOWN``
    outcome fact. The boundary then strictly reads back the exact
    durable c4b2 authorization/outcome pair through the repository's
    ``get_spawn_provider_attempt`` and ``get_spawn_provider_outcome``
    reads, mints the one authority-bearing
    ``ReconcileSidecarSpawnOutcome`` only through the real c4b3a
    module-private mint over exactly that durable pair, and performs
    exactly one ``reconcile_one`` invocation of the existing real
    c4b3a ``SidecarSpawnProviderReconciliationService`` over the same
    open store's real repository port with the one separate pure
    in-memory reconcile-only fixed REJECTED/no-handle stub port. The
    boundary fails closed on every drift: the reconciliation must
    invoke the reconcile-only stub exactly once and never invoke the
    spawn stub a second time — no spawn exists anywhere in the
    reconciliation path — the disposition must be exactly the one
    appended classification, the durable observation must be exactly
    the rejected state with no handle bound to the same
    authorization, and the strict re-reads must prove the unchanged
    prefix-3 facts: the same checkpoint tuple observed before the
    provider execution (no sequence-4 or later row), the unchanged
    committed manifest, the unchanged durable ``REQUESTED`` record,
    the unchanged immutable ``UNKNOWN`` outcome, and exactly the one
    appended observation row as the whole bounded history. The
    additive V3-06I terminal-proof steps bracket the one bounded
    reconciliation with two distinct read-only verifier invocations:
    before it, exactly one
    ``SidecarSpawnEffectVerifier.verify_spawn_effect`` call over the
    same strictly read durable pair — through the one narrow counting
    read source performing exactly the three strict reads — must
    fail closed with the one fixed typed unresolved-terminal-truth
    rejection, proving the original ``UNKNOWN`` outcome with an
    empty bounded history mints nothing while value-equal strict
    read-only snapshots prove the failed attempt wrote nothing;
    after it, a second verifier call over the same retained
    original ``UNKNOWN`` pair and the exact one-row bounded history
    mints the one terminal reconciled rejected proof, again between
    value-equal strict read-only snapshots and with both stub
    counters unchanged — so the minted proof itself proves the
    original outcome was retained ``UNKNOWN`` and closed by exactly
    the one terminal rejected observation. The
    minted proof, its private verifier capability, the completion
    request, the original completion object, the C4A request and
    result objects, the C4B1 request value, the exact C4B1 record,
    the one ``ExecuteSidecarSpawnAttempt`` value, the executor's
    private command and grant capabilities, both stub ports, the
    typed evidence values, the minted reconciliation request and its
    one-object one-use capability, the full records, the
    verification request, and the minted terminal proof are never
    serialized, copied, reconstructed, or returned: the only return
    value is the fixed seven-field safe tuple — the disposition
    classification, the durable observation state classification,
    the three minimum non-secret durable identifiers (attempt
    id, authorization id, observation id), and the fixed proof
    classification pair (the closed terminal proof-source value plus
    the closed accepted/rejected effect disposition). The store
    handle is closed on every path.
    """

    _install_v3_06a_namespace_stubs()
    _require_store_path_outside_checkout(request)
    from trader.application.sidecar_prepare_completion import (
        CompleteSidecarPrepareRequest,
        SidecarPrepareCompletionService,
    )
    from trader.application.sidecar_prepare_effect_proof import (
        SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        SidecarPrepareEffectVerifier,
        SidecarPrepareEffectVerifierIdentity,
        VerifySidecarPrepareEffectRequest,
    )
    from trader.application.sidecar_spawn_attempt_request import (
        RequestSidecarSpawnAttempt,
        SidecarSpawnAttemptRequestService,
    )
    from trader.application.sidecar_spawn_effect_proof import (
        _UNRESOLVED_TERMINAL_TRUTH_TEXT,
        SidecarSpawnEffectDisposition,
        SidecarSpawnEffectProofRejection,
        SidecarSpawnEffectProofSource,
        SidecarSpawnEffectVerifier,
        VerifySidecarSpawnEffectRequest,
    )
    from trader.application.sidecar_spawn_intent import (
        IssueSidecarSpawnIntentRequest,
        SidecarSpawnIntentIssuanceService,
    )
    from trader.application.sidecar_spawn_provider_outcome import (
        ExecuteSidecarSpawnAttempt,
        SidecarSpawnProviderExecutor,
    )
    from trader.application.sidecar_spawn_provider_reconciliation import (
        SidecarSpawnProviderReconciliationDisposition,
        SidecarSpawnProviderReconciliationService,
        _mint_reconcile_sidecar_spawn_outcome,
    )
    from trader.persistence.sidecar_spawn_provider_outcome import (
        SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    )
    from trader.persistence.sidecar_spawn_provider_reconciliation import (
        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    )
    from trader.persistence.store import CandidateStore

    occurred_at = _parse_request_utc(request["occurred_at"])
    store = CandidateStore.open(request["v3_store_path"])
    try:
        repository = store.sidecar_repository()
        occurrence = repository.get(request["occurrence_id"])
        if occurrence is None:
            raise ValueError(
                "the V3-06H typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        checkpoints = occurrence.checkpoints
        if len(checkpoints) != 1:
            raise ValueError(
                "the V3-06H typed-port request names an occurrence "
                "without the exact sequence-1 prepare intent prefix; "
                "the application port fails closed"
            ) from None
        intent = checkpoints[0]
        record = repository.get_prepare_manifest(request["occurrence_id"])
        if record is None:
            raise ValueError(
                "the V3-06H typed-port request names an occurrence with "
                "no committed prepare manifest; the application port "
                "fails closed"
            ) from None
        # The genuine c3b verifier, exactly as in 06C/06D/06E/06F/06G:
        # one real verifier construction over the same narrow 06C proof
        # source, one verify call whose every field is an expectation
        # copied from the durable reads above. The minted proof exists
        # only in this task's memory from here on.
        proof = SidecarPrepareEffectVerifier(
            _V3_06CIsolatedPrepareEffectProofSource(
                repository, request["occurrence_id"]
            )
        ).verify_prepare_effect(
            VerifySidecarPrepareEffectRequest(
                proof_contract_version=(
                    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
                occurrence_id=occurrence.occurrence_id,
                parent_job_identity=occurrence.parent_job.identity,
                parent_job_fingerprint=occurrence.parent_job_fingerprint,
                intent_checkpoint_id=intent.checkpoint_id,
                intent_fingerprint=intent.semantic_fingerprint,
                phase=intent.phase,
                intent_idempotency_key=intent.idempotency_key,
                operation_key=intent.operation_key,
                evidence=intent.evidence,
                expected_manifest_id=record.manifest.manifest_id,
                expected_manifest_fingerprint=(
                    record.manifest.manifest_fingerprint
                ),
            )
        )
        # The exact in-memory proof plus the ownership/time capability,
        # straight to the existing real c3c service over the same open
        # store's strict repository port — exactly one call, the
        # genuine prerequisite sequence-2 PREPARE COMPLETED write. The
        # returned completion object is the one original object.
        completion = SidecarPrepareCompletionService(
            repository
        ).complete_prepare(
            CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        completion_record = completion.checkpoint
        if completion_record is None:
            raise ValueError(
                "the V3-06H typed-port prerequisite prepare completion "
                "made no committed sequence-2 write; the application "
                "port fails closed"
            ) from None
        baseline = repository.get(request["occurrence_id"])
        if baseline is None:
            raise ValueError(
                "the V3-06H typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline_checkpoints = baseline.checkpoints
        if (
            len(baseline_checkpoints) != 2
            or baseline_checkpoints[1].sequence != 2
            or baseline_checkpoints[1].phase != "prepare"
            or baseline_checkpoints[1].kind != "completed"
            or baseline_checkpoints[1].occurrence_id
            != request["occurrence_id"]
            or baseline_checkpoints[1].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline_checkpoints[1].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline_checkpoints[1].occurred_at != occurred_at
            or baseline_checkpoints[1].checkpoint_id
            != completion_record.checkpoint_id
            or baseline_checkpoints[1].semantic_fingerprint
            != completion_record.semantic_fingerprint
            or baseline_checkpoints[1].predecessor_checkpoint_id
            != intent.checkpoint_id
            or baseline_checkpoints[1].predecessor_fingerprint
            != intent.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06H typed-port observed durable state without "
                "the exact legal sequence-2 completion baseline; the "
                "application port fails closed"
            ) from None
        # The exact ORIGINAL completion object — no serialization,
        # copy, or reconstruction — straight to the existing real c4a
        # service over the same open store's strict repository port,
        # keeping the request's valid leased instant: the genuine
        # committed sequence-3 baseline is this boundary's
        # prerequisite.
        result = SidecarSpawnIntentIssuanceService(
            repository
        ).issue_spawn_intent(
            IssueSidecarSpawnIntentRequest(
                prepare_completion=completion,
                expected_attempt_count=request["expected_attempt_count"],
                occurred_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        spawn_record = result.checkpoint
        if spawn_record is None:
            raise ValueError(
                "the V3-06H typed-port prerequisite spawn intent made "
                "no committed sequence-3 write; the application port "
                "fails closed"
            ) from None
        # The strict prefix-3 baseline observation, exactly as in
        # 06F/06G: one further strict repository read must observe the
        # resulting legal sequence-3 checkpoint as the current durable
        # prefix and the committed manifest must still equal the
        # manifest record read before completion; never trusting the
        # in-memory C4A result object alone. This exact checkpoint
        # tuple is also the frozen prefix-3 fact the post-
        # reconciliation strict re-read below must observe unchanged.
        baseline3 = repository.get(request["occurrence_id"])
        if baseline3 is None:
            raise ValueError(
                "the V3-06H typed-port request names an occurrence not "
                "registered in the named store; the application port "
                "fails closed"
            ) from None
        baseline3_checkpoints = baseline3.checkpoints
        if (
            len(baseline3_checkpoints) != 3
            or baseline3_checkpoints[2].sequence != 3
            or baseline3_checkpoints[2].phase != "spawn"
            or baseline3_checkpoints[2].kind != "intent"
            or baseline3_checkpoints[2].occurrence_id
            != request["occurrence_id"]
            or baseline3_checkpoints[2].parent_job_id
            != occurrence.parent_job.identity.job_id
            or baseline3_checkpoints[2].authorized_attempt_count
            != request["expected_attempt_count"]
            or baseline3_checkpoints[2].occurred_at != occurred_at
            or baseline3_checkpoints[2].checkpoint_id
            != spawn_record.checkpoint_id
            or baseline3_checkpoints[2].semantic_fingerprint
            != spawn_record.semantic_fingerprint
            or baseline3_checkpoints[2].predecessor_checkpoint_id
            != completion_record.checkpoint_id
            or baseline3_checkpoints[2].predecessor_fingerprint
            != completion_record.semantic_fingerprint
        ):
            raise ValueError(
                "the V3-06H typed-port observed durable state without "
                "the exact legal sequence-3 spawn-intent baseline; the "
                "application port fails closed"
            ) from None
        baseline3_manifest = repository.get_prepare_manifest(
            request["occurrence_id"]
        )
        if (
            baseline3_manifest is None
            or baseline3_manifest.manifest.manifest_id
            != record.manifest.manifest_id
            or baseline3_manifest.manifest.manifest_fingerprint
            != record.manifest.manifest_fingerprint
        ):
            raise ValueError(
                "the V3-06H typed-port observed a post-spawn committed "
                "manifest differing from the manifest read before "
                "completion; the application port fails closed"
            ) from None
        # The exact ORIGINAL C4A result object — no serialization,
        # copy, or reconstruction — straight to the existing real c4b1
        # service over the same open store's strict repository port,
        # selecting the same fixed one-based unit of the descriptor's
        # two-unit inventory with the request's valid leased instant.
        attempt_record = SidecarSpawnAttemptRequestService(
            repository
        ).request_spawn_attempt(
            RequestSidecarSpawnAttempt(
                spawn_intent_result=result,
                unit_ordinal=_REQUEST_SPAWN_ATTEMPT_UNIT_ORDINAL,
                expected_attempt_count=request["expected_attempt_count"],
                requested_at=occurred_at,
                claim_token=request["claim_token"],
            )
        )
        # The strict durable REQUESTED readback: the one strict
        # repository read over the selected unit must return exactly the
        # record the C4B1 call returned — the exact durable REQUESTED
        # record is the prefix-3 baseline the executor below consumes,
        # never the in-memory result object alone.
        durable_spawn_attempt = repository.get_spawn_attempt(
            request["occurrence_id"], attempt_record.request.unit_id
        )
        if (
            durable_spawn_attempt is None
            or durable_spawn_attempt != attempt_record
        ):
            raise ValueError(
                "the V3-06H typed-port strictly read back a "
                "spawn-attempt record that is not the exact durable "
                "REQUESTED record the request boundary returned; the "
                "application port fails closed"
            ) from None
        # The one frozen executor request, built only from the exact
        # durable record, the request's attempt count, the request's
        # parsed leased instant as the one dispatch time, and the
        # request's claim token — exactly the 06G construction.
        execute_request = ExecuteSidecarSpawnAttempt(
            spawn_attempt_record=durable_spawn_attempt,
            expected_attempt_count=request["expected_attempt_count"],
            dispatch_at=occurred_at,
            claim_token=request["claim_token"],
        )
        spawn_stub_provider = _V3_06HFixedUnknownResponseStubProvider()
        executor = SidecarSpawnProviderExecutor(
            repository, spawn_stub_provider
        )
        # The one C4B2 execution: the fresh pre-call authorization
        # grants the one provider call, so the fixed UNKNOWN-response
        # stub is invoked exactly once and the executor alone appends
        # exactly one immutable UNKNOWN outcome fact from the one
        # fixed synthetic unknown evidence.
        unknown_outcome_record = executor.execute_one(execute_request)
        if spawn_stub_provider.spawn_calls != 1:
            raise ValueError(
                "the V3-06H fresh authorization did not invoke the one "
                "fixed UNKNOWN-response provider stub exactly once; "
                "the application port fails closed"
            ) from None
        unknown_outcome = unknown_outcome_record.outcome
        if (
            unknown_outcome.state
            != SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
            or unknown_outcome.external_handle is not None
            or unknown_outcome.unknown_reason is None
            or unknown_outcome.spawn_attempt_id
            != durable_spawn_attempt.request.attempt_id
            or unknown_outcome.unit_id
            != durable_spawn_attempt.request.unit_id
        ):
            raise ValueError(
                "the V3-06H durable provider outcome is not the one "
                "unknown outcome bound to the same REQUESTED attempt "
                "and unit; the application port fails closed"
            ) from None
        # The strict durable c4b2 pair readback: the two strict
        # repository reads must return exactly the durable
        # authorization and the exact immutable UNKNOWN outcome the
        # executor appended — the durable pair the reconciliation
        # request below is minted over, never the in-memory result
        # object alone.
        durable_authorization = repository.get_spawn_provider_attempt(
            unknown_outcome.provider_idempotency_key
        )
        if durable_authorization is None:
            raise ValueError(
                "the V3-06H typed-port strictly read back no durable "
                "spawn-provider authorization for the appended unknown "
                "outcome; the application port fails closed"
            ) from None
        durable_outcome = repository.get_spawn_provider_outcome(
            durable_authorization.authorization.authorization_id
        )
        if (
            durable_outcome is None
            or durable_outcome != unknown_outcome_record
        ):
            raise ValueError(
                "the V3-06H typed-port strictly read back a provider "
                "outcome that is not the exact durable unknown outcome "
                "the executor appended; the application port fails "
                "closed"
            ) from None
        # The additive V3-06I fail-closed terminal-proof attempt: with
        # only the original UNKNOWN outcome and an empty bounded
        # history, the same read-only verifier over the same strictly
        # read durable pair must fail closed — terminal truth is
        # absent, so no spawn effect is proven — and the failed
        # attempt must write nothing and call nothing.
        fail_closed_source = _V3_06IIsolatedSpawnEffectProofSource(
            repository
        )
        snapshot_before_fail_closed = _v3_06i_readonly_snapshot(
            repository,
            request["occurrence_id"],
            durable_spawn_attempt.request.unit_id,
            unknown_outcome.provider_idempotency_key,
            durable_authorization.authorization.authorization_id,
        )
        try:
            SidecarSpawnEffectVerifier(
                fail_closed_source
            ).verify_spawn_effect(
                VerifySidecarSpawnEffectRequest(
                    attempt_record=durable_authorization,
                    outcome_record=durable_outcome,
                )
            )
        except SidecarSpawnEffectProofRejection as rejection:
            if str(rejection) != _UNRESOLVED_TERMINAL_TRUTH_TEXT:
                raise ValueError(
                    "the V3-06I fail-closed terminal-proof attempt "
                    "rejected for an unexpected category; the "
                    "application port fails closed"
                ) from None
        else:
            raise ValueError(
                "the V3-06I unresolved original UNKNOWN outcome "
                "unexpectedly minted a spawn-effect proof; the "
                "application port fails closed"
            ) from None
        if (
            fail_closed_source.attempt_reads,
            fail_closed_source.outcome_reads,
            fail_closed_source.history_reads,
        ) != (1, 1, 1):
            raise ValueError(
                "the V3-06I fail-closed terminal-proof attempt did not "
                "perform exactly the three strict reads; the "
                "application port fails closed"
            ) from None
        if (
            _v3_06i_readonly_snapshot(
                repository,
                request["occurrence_id"],
                durable_spawn_attempt.request.unit_id,
                unknown_outcome.provider_idempotency_key,
                durable_authorization.authorization.authorization_id,
            )
            != snapshot_before_fail_closed
        ):
            raise ValueError(
                "the V3-06I fail-closed terminal-proof attempt changed "
                "any strictly read durable fact; the application port "
                "fails closed"
            ) from None
        if spawn_stub_provider.spawn_calls != 1:
            raise ValueError(
                "the V3-06I fail-closed terminal-proof attempt invoked "
                "the fixed UNKNOWN-response provider stub; the "
                "application port fails closed"
            ) from None
        # The one authority-bearing reconciliation request, minted only
        # by the real c4b3a module-private mint over exactly that
        # durable pair; the service below independently strict-reads
        # both records again and requires exact equality.
        reconcile_request = _mint_reconcile_sidecar_spawn_outcome(
            attempt_record=durable_authorization,
            outcome_record=durable_outcome,
        )
        reconcile_stub_port = _V3_06HFixedRejectionReconcileStubPort()
        reconciliation = SidecarSpawnProviderReconciliationService(
            repository, reconcile_stub_port
        )
        # The one bounded reconciliation invocation: the unchanged real
        # service alone consumes the request's one query authorization,
        # strict-reads the same durable pair, validates the injected
        # reconciliation binding, reads the empty bounded history,
        # performs exactly one read-only reconcile query through the
        # separate in-memory stub port, and appends exactly one
        # immutable rejected observation.
        outcome_reconciliation = reconciliation.reconcile_one(
            reconcile_request
        )
        if reconcile_stub_port.reconcile_calls != 1:
            raise ValueError(
                "the V3-06H bounded reconciliation did not invoke the "
                "one fixed-response reconcile-only stub port exactly "
                "once; the application port fails closed"
            ) from None
        if spawn_stub_provider.spawn_calls != 1:
            raise ValueError(
                "the V3-06H reconciliation invoked the spawn provider "
                "stub again; no spawn exists anywhere in the "
                "reconciliation path; the application port fails closed"
            ) from None
        if outcome_reconciliation.disposition is not (
            SidecarSpawnProviderReconciliationDisposition.APPENDED
        ):
            raise ValueError(
                "the V3-06H bounded reconciliation did not append its "
                "one observation; the application port fails closed"
            ) from None
        observation = outcome_reconciliation.observation.observation
        if (
            observation.state
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE
            or observation.external_handle is not None
            or observation.unknown_reason is not None
            or observation.request.authorization_id
            != durable_authorization.authorization.authorization_id
        ):
            raise ValueError(
                "the V3-06H durable reconciliation observation is not "
                "the one rejected observation bound to the same "
                "authorization; the application port fails closed"
            ) from None
        # The strict unchanged-facts observation: the reconciliation
        # appended exactly one observation row and changed nothing
        # else — the prefix-3 checkpoint chain is exactly the same
        # tuple observed before the provider execution (no sequence-4
        # or later row exists), the committed manifest is unchanged,
        # the durable REQUESTED record is unchanged, the immutable
        # UNKNOWN outcome is unchanged, and the bounded observation
        # history holds exactly the one appended record.
        final_occurrence = repository.get(request["occurrence_id"])
        if final_occurrence is None or (
            final_occurrence.checkpoints != baseline3_checkpoints
        ):
            raise ValueError(
                "the V3-06H reconciliation observed a changed prefix-3 "
                "checkpoint chain; the application port fails closed"
            ) from None
        final_manifest = repository.get_prepare_manifest(
            request["occurrence_id"]
        )
        if (
            final_manifest is None
            or final_manifest.manifest.manifest_id
            != record.manifest.manifest_id
            or final_manifest.manifest.manifest_fingerprint
            != record.manifest.manifest_fingerprint
        ):
            raise ValueError(
                "the V3-06H reconciliation observed a changed committed "
                "manifest; the application port fails closed"
            ) from None
        final_spawn_attempt = repository.get_spawn_attempt(
            request["occurrence_id"], durable_spawn_attempt.request.unit_id
        )
        if (
            final_spawn_attempt is None
            or final_spawn_attempt != attempt_record
        ):
            raise ValueError(
                "the V3-06H reconciliation observed a changed durable "
                "REQUESTED spawn-attempt record; the application port "
                "fails closed"
            ) from None
        final_outcome = repository.get_spawn_provider_outcome(
            durable_authorization.authorization.authorization_id
        )
        if (
            final_outcome is None
            or final_outcome != unknown_outcome_record
        ):
            raise ValueError(
                "the V3-06H reconciliation observed a changed immutable "
                "provider outcome; the application port fails closed"
            ) from None
        final_history = repository.list_spawn_provider_reconciliations(
            durable_authorization.authorization.authorization_id
        )
        if final_history != (outcome_reconciliation.observation,):
            raise ValueError(
                "the V3-06H reconciliation observation history is not "
                "exactly the one appended observation; the application "
                "port fails closed"
            ) from None
        # The additive V3-06I terminal-proof step: the same single
        # read-only verifier call over the same retained original
        # UNKNOWN durable pair now mints the one genuine terminal
        # reconciled rejected proof from exactly the one-row bounded
        # history the strict re-read above observed — the proof's own
        # derivation requires the original outcome to still be the
        # retained UNKNOWN closed by exactly one terminal observation,
        # so the minted proof itself proves the original was retained
        # and the appended C4B3A disposition closed it — bracketed by
        # value-equal strict read-only snapshots and with both stub
        # counters unchanged.
        proof_source = _V3_06IIsolatedSpawnEffectProofSource(repository)
        snapshot_before_proof = _v3_06i_readonly_snapshot(
            repository,
            request["occurrence_id"],
            durable_spawn_attempt.request.unit_id,
            unknown_outcome.provider_idempotency_key,
            durable_authorization.authorization.authorization_id,
        )
        effect_proof = SidecarSpawnEffectVerifier(
            proof_source
        ).verify_spawn_effect(
            VerifySidecarSpawnEffectRequest(
                attempt_record=durable_authorization,
                outcome_record=durable_outcome,
            )
        )
        if (
            effect_proof.proof_source
            is not SidecarSpawnEffectProofSource.TERMINAL_RECONCILED
            or effect_proof.effect_disposition
            is not SidecarSpawnEffectDisposition.REJECTED
        ):
            raise ValueError(
                "the V3-06I terminal spawn-effect proof is not the one "
                "terminal reconciled rejected proof of this durable "
                "scene; the application port fails closed"
            ) from None
        if (
            proof_source.attempt_reads,
            proof_source.outcome_reads,
            proof_source.history_reads,
        ) != (1, 1, 1):
            raise ValueError(
                "the V3-06I terminal spawn-effect verification did not "
                "perform exactly the three strict reads; the "
                "application port fails closed"
            ) from None
        if (
            _v3_06i_readonly_snapshot(
                repository,
                request["occurrence_id"],
                durable_spawn_attempt.request.unit_id,
                unknown_outcome.provider_idempotency_key,
                durable_authorization.authorization.authorization_id,
            )
            != snapshot_before_proof
        ):
            raise ValueError(
                "the V3-06I terminal spawn-effect proof changed any "
                "strictly read durable fact; the application port "
                "fails closed"
            ) from None
        if (
            spawn_stub_provider.spawn_calls != 1
            or reconcile_stub_port.reconcile_calls != 1
        ):
            raise ValueError(
                "the V3-06I terminal spawn-effect proof invoked either "
                "stub port; the application port fails closed"
            ) from None
        # Fixed successful boundary: the one bounded reconciliation
        # invocation and the one read-only terminal-proof verification
        # both returned without raising and every strict drift check
        # passed, before the finally cleanup below runs (the marker is
        # written only here, never on its raise paths).
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_SERVICE_CALL_RETURN)
    finally:
        store.close()
        # Fixed successful boundary: the store close returned inside
        # this finally cleanup; the marker is written only after that
        # close returned, never when it raises.
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_STORE_CLOSE_COMPLETE)
    return (
        outcome_reconciliation.disposition.value,
        observation.state,
        durable_spawn_attempt.request.attempt_id,
        durable_authorization.authorization.authorization_id,
        observation.observation_id,
        effect_proof.proof_source.value,
        effect_proof.effect_disposition.value,
    )


#: One flow-run process is allowed exactly one typed application-port
#: invocation; the guard fails closed on any second invocation instead
#: of letting an unbounded call pattern pass silently.
_PORT_INVOCATIONS = 0


class V3_06ATypedSidecarIntentPort:
    """The one explicitly injected typed test-owned application port.

    Deliberately stateless (its pickled task-parameter form carries no
    value): the test-owned request file supplies every typed request
    value, and the fixed repr keeps the persisted parameter surface
    value-free.
    """

    __slots__ = ()

    def __repr__(self) -> str:  # Prefect renders parameters/logs
        return "<v3-06a typed daily-review sidecar intent application port>"

    def issue_next_prepare_intent(self) -> str:
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] != PORT_MODE_ISSUE:
            raise V3_06AFixedApplicationPortFailure
        return _invoke_application_service_once(request)

    def persist_prepare_manifest(self) -> str:
        # The additive V3-06B typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # persist-prepare boundary whose only return value is the one
        # fixed operational marker.
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] == PORT_MODE_PERSIST_PREPARE_INVALID_RESULT:
            _persist_prepare_invalid_result_once(request)
            raise AssertionError(
                "the V3-06B invalid-result helper unexpectedly returned"
            )
        if request["port_mode"] != PORT_MODE_PERSIST_PREPARE:
            raise V3_06AFixedApplicationPortFailure
        return _persist_prepare_once(request)

    def verify_prepare_effect(self) -> tuple:
        # The additive V3-06C typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # read-only prepare-effect verification boundary whose only
        # return value is the fixed five-field safe identifier tuple.
        # The one controlled missing-evidence mode routes to the same
        # boundary with the controlled-absence source, letting the
        # verifier's own existing typed rejection propagate unchanged.
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] not in (
            PORT_MODE_VERIFY_PREPARE_EFFECT,
            PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE,
        ):
            raise V3_06AFixedApplicationPortFailure
        return _verify_prepare_effect_once(request)

    def complete_prepare(self) -> tuple:
        # The additive V3-06D typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # proof-gated prepare-completion boundary whose only return
        # value is the fixed three-field classification tuple. The one
        # lease-fence mode routes to the same boundary, whose single
        # derivation branch derives the occurrence time from the
        # strictly read durable lease_until (failing closed when the
        # parent holds no lease), so the unchanged real repository
        # fence inside the unchanged real service alone yields the
        # zero-write fence classification.
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] not in (
            PORT_MODE_COMPLETE_PREPARE,
            PORT_MODE_COMPLETE_PREPARE_LEASE_FENCE,
        ):
            raise V3_06AFixedApplicationPortFailure
        return _complete_prepare_once(request)

    def issue_spawn_intent(self) -> tuple:
        # The additive V3-06E typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # proof-gated spawn-intent boundary whose only return value is
        # the fixed three-field classification tuple. The one
        # lease-fence mode routes to the same boundary, whose single
        # derivation branch derives the C4A occurrence time from the
        # strictly read durable lease_until (failing closed when the
        # parent holds no lease) while the preceding real C3C call
        # always keeps the request's valid leased instant, so the
        # unchanged real repository fence inside the unchanged real
        # c4a service alone yields the zero-write fence
        # classification after the genuine prerequisite sequence-2
        # write.
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] not in (
            PORT_MODE_ISSUE_SPAWN_INTENT,
            PORT_MODE_ISSUE_SPAWN_INTENT_LEASE_FENCE,
        ):
            raise V3_06AFixedApplicationPortFailure
        return _issue_spawn_intent_once(request)

    def request_spawn_attempt(self) -> tuple:
        # The additive V3-06F typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # proof-gated spawn-attempt-request boundary that keeps the
        # original genuine committed C4A result in memory and hands it
        # straight to the existing real c4b1 request service. The one
        # fence mode routes to the same boundary, whose single
        # derivation branch derives the requested time from the
        # strictly read durable lease_until (failing closed when the
        # parent holds no lease) while both the preceding real C3C and
        # C4A calls always keep the request's valid leased instant, so
        # the unchanged real repository fence inside the unchanged
        # real c4b1 service alone rejects at the existing equality
        # boundary with zero C4B1 writes; whose only return value —
        # on the success row alone — is the fixed four-field safe
        # tuple carrying the fixed ``requested`` classification plus
        # the three minimum non-secret durable request identifiers.
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] not in (
            PORT_MODE_REQUEST_SPAWN_ATTEMPT,
            PORT_MODE_REQUEST_SPAWN_ATTEMPT_LEASE_FENCE,
        ):
            raise V3_06AFixedApplicationPortFailure
        return _request_spawn_attempt_once(request)

    def spawn_provider_outcome(self) -> tuple:
        # The additive V3-06G typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # proof-gated spawn-provider-outcome boundary that runs the
        # same genuine prefix-3 → C4B1 REQUESTED chain the 06F success
        # row runs, strictly reads back the exact durable REQUESTED
        # record, and then executes the exact same frozen
        # ExecuteSidecarSpawnAttempt value twice through the existing
        # real C4B2 executor over the same open store's real repository
        # port with the one pure in-memory fixed-response stub
        # provider: the first execution is the fresh authorization
        # invoking the stub exactly once and appending exactly one
        # immutable accepted outcome, the second execution is the
        # exact replay returning the same durable outcome with zero
        # further provider calls, authorizations, or outcomes, and the
        # additive V3-06I terminal-proof step then performs exactly one
        # read-only ``verify_spawn_effect`` call over the strictly read
        # durable c4b2 pair, between value-equal strict read-only
        # snapshots. The additive V3-06K completion modes route to the
        # same boundary: the ``spawn_completion`` row extends that
        # chain to the complete two-unit all-accepted C4C1 inventory —
        # one further bounded C4B2 authorization over a second
        # hermetic fixed-response in-memory stub carrying the one fixed
        # DISTINCT second synthetic external handle — and then invokes
        # the existing real C4C2 ``complete_spawn`` exactly once (plus
        # its exact same-request prefix-4 replay) over one narrow
        # counting port delegating every call to the real repository
        # writer, proving exactly one committed sequence-4 SPAWN
        # COMPLETED record, the strict readback, the current prefix-4
        # projection, and the zero-append zero-provider-call replay;
        # the ``spawn_completion_rejected`` row reuses the exact 06J
        # mixed inventory and proves the closed zero-write
        # ``rejected_units_blocked`` disposition with zero port IO and
        # the unchanged prefix-3/parent/accepted-outcome facts. The
        # additive V3-06L projection modes route to the same boundary
        # and add only the unchanged real c4d1 pure projector over the
        # exact C4C2 result the chain above returned — two strict
        # ordered per-unit specifications with distinct
        # content-addressed prospective identities and their identical
        # same-request replay projection on the accepted row, one
        # fail-closed typed rejection on the blocked row — counted by
        # one separate projector-call counter, never another spawn.
        # The one additive V3-06N publication mode routes to the same
        # boundary and adds only the unchanged real d4b2b2b
        # publication entry over the exact genuine C4C2 result: one
        # fixture-fresh initialized private POSIX root beneath the
        # scenario's temporary root, one fixed preselected ordinal
        # published and exactly replayed under the identical request,
        # the strict d4b1 derivation/resolution proof, the other
        # ordinal's typed absence, one controlled invalid-ordinal
        # zero-write rejection, and the unchanged unverified
        # publication label of the source-bound child candidates.
        # The
        # only return value is the fixed seven-field safe tuple: the
        # durable outcome state classification, the fixed replay
        # classification, the three minimum non-secret durable
        # identifiers (attempt id, selected unit id, authorization id),
        # and the fixed proof classification pair (terminal
        # proof-source value plus accepted/rejected disposition).
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if request["port_mode"] not in (
            PORT_MODE_SPAWN_PROVIDER_OUTCOME,
            PORT_MODE_SPAWN_TERMINAL_INVENTORY,
            PORT_MODE_SPAWN_COMPLETION,
            PORT_MODE_SPAWN_COMPLETION_REJECTED,
            PORT_MODE_SPAWN_COMPLETION_PROJECTION,
            PORT_MODE_SPAWN_COMPLETION_PROJECTION_REJECTED,
            PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY,
            PORT_MODE_SPAWN_COMPLETION_ENVELOPE_POLICY_REJECTED,
            PORT_MODE_SPAWN_COMPLETION_INPUT_PUBLICATION,
            PORT_MODE_SPAWN_COMPLETION_CHILD_REGISTRATION,
        ):
            raise V3_06AFixedApplicationPortFailure
        return _spawn_provider_outcome_once(request)

    def reconcile_spawn_provider_outcome(self) -> tuple:
        # The additive V3-06H typed application-port path: the same
        # one-call process guard, genuine-Prefect-context proof, and
        # fixed non-sensitive controlled failure, routed to the one
        # proof-gated spawn-provider-reconciliation boundary that runs
        # the same genuine prefix-3 → C4B1 REQUESTED chain the 06F
        # success row runs, executes exactly one C4B2 executor pass
        # over the fixed UNKNOWN-response in-memory stub provider to
        # append the one durable UNKNOWN outcome fact, strictly reads
        # back the exact durable c4b2 authorization/outcome pair, and
        # performs exactly one real C4B3A ``reconcile_one`` invocation
        # over the same open store's real repository port with the one
        # separate in-memory reconcile-only fixed REJECTED/no-handle
        # stub port — which exposes no spawn method, so no spawn
        # exists anywhere in the reconciliation path — and the
        # additive V3-06I terminal-proof steps bracket that one
        # invocation: the same read-only ``verify_spawn_effect`` call
        # fails closed on the unresolved original UNKNOWN before it
        # and mints the one terminal reconciled proof from the
        # retained UNKNOWN pair and the exact one-row history after
        # it, each between value-equal strict read-only snapshots.
        # The only return
        # value is the fixed seven-field safe tuple: the disposition
        # classification, the durable observation state
        # classification, the three minimum non-secret durable
        # identifiers (attempt id, authorization id, observation id),
        # and the fixed proof classification pair (terminal
        # proof-source value plus accepted/rejected disposition).
        global _PORT_INVOCATIONS
        _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_METHOD_ENTRY)
        _PORT_INVOCATIONS += 1
        if _PORT_INVOCATIONS > 1:
            raise AssertionError(
                "the V3-06A typed application port was invoked more than "
                "once in one flow-run process"
            )
        request = _load_request()
        _require_prefect_runtime_available(request)
        if (
            request["port_mode"]
            != PORT_MODE_SPAWN_PROVIDER_RECONCILIATION
        ):
            raise V3_06AFixedApplicationPortFailure
        return _reconcile_spawn_provider_outcome_once(request)


@prefect.task(
    # ``task_run_name`` (the pinned decorator's supported task-run-name
    # parameter, a plain-string template over no parameters) pins the
    # persisted task-run name to the exact frozen literal: the pinned
    # default appends a generated suffix the frozen reader assertion
    # must not be loosened to accept.
    name=FIXTURE_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_FLOW_AND_TASK_NAME,
)
def typed_sidecar_intent_task(
    port: V3_06ATypedSidecarIntentPort,
) -> str:
    # The sole task: one typed application-port invocation whose only
    # observation is the V3 typed disposition value — terminal
    # COMPLETED/FAILED states are operational evidence only and no
    # semantic outcome is created, validated, promoted, or inferred.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    disposition = port.issue_next_prepare_intent()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return disposition


@prefect.flow(name=FIXTURE_FLOW_AND_TASK_NAME)
def v3_06a_typed_sidecar_flow() -> None:
    # The flow takes no parameters (the scheduled run carries none) and
    # injects the one typed test-owned port object into its sole task.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    typed_sidecar_intent_task(V3_06ATypedSidecarIntentPort())
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)


@prefect.task(
    # The same pinned task-run-name discipline as the 06A sole task
    # above: the exact frozen distinct 06B literal (never the
    # V3-05F/05G name) pins the persisted task-run name with no
    # generated suffix, so the 06B reader assertions stay exact.
    name=FIXTURE_06B_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06B_FLOW_AND_TASK_NAME,
)
def typed_sidecar_prepare_persistence_task(
    port: V3_06ATypedSidecarIntentPort,
) -> str:
    # The sole 06B task: one typed persist-prepare application-port
    # invocation whose only result is the one fixed operational
    # marker — terminal COMPLETED/FAILED states are operational
    # evidence only and no semantic outcome is created, validated,
    # promoted, or inferred.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    operational_marker = port.persist_prepare_manifest()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return operational_marker


@prefect.flow(name=FIXTURE_06B_FLOW_AND_TASK_NAME)
def v3_06b_persist_prepare_flow() -> None:
    # The dedicated additive 06B flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, and
    # the frozen distinct name so the 06A reader assertions stay
    # exact.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    typed_sidecar_prepare_persistence_task(V3_06ATypedSidecarIntentPort())
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)


@prefect.task(
    # The same pinned task-run-name discipline as the two sole tasks
    # above: the exact frozen distinct 06C literal pins the persisted
    # task-run name with no generated suffix, so the 06C reader
    # assertions stay exact.
    name=FIXTURE_06C_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06C_FLOW_AND_TASK_NAME,
)
def typed_sidecar_prepare_effect_proof_task(
    port: V3_06ATypedSidecarIntentPort,
) -> tuple:
    # The sole 06C task: one typed read-only prepare-effect-proof
    # application-port invocation whose only result is the fixed
    # five-field safe identifier tuple — proof id, proof fingerprint,
    # and the verified committed manifest id/fingerprint plus the
    # bound intent checkpoint id. Terminal COMPLETED/FAILED states
    # are operational evidence only and no semantic outcome is
    # created, validated, promoted, or inferred.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    proof_identifiers = port.verify_prepare_effect()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return proof_identifiers


@prefect.flow(
    name=FIXTURE_06C_FLOW_AND_TASK_NAME,
    # The one deliberate result-persistence opt-in of this fixture: the
    # pinned runtime keeps flow returns in memory by default, so only
    # this 06C flow persists its result — the fixed safe identifier
    # tuple — through the pinned result store beneath the run-owned
    # PREFECT_HOME, which is the one bounded channel the executor's
    # post-run client read observes. The 06A/06B flows keep the
    # default and persist nothing.
    persist_result=True,
)
def v3_06c_verify_prepare_effect_flow() -> tuple:
    # The dedicated additive 06C flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, the
    # frozen distinct name so the 06A/06B reader assertions stay
    # exact, and the sole task's safe identifier tuple as the flow's
    # own return value — the one bounded operational exposure of the
    # minted proof's fixed safe identifiers (the pinned runtime
    # resolves the task future into its value at the flow boundary).
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    proof_identifiers = typed_sidecar_prepare_effect_proof_task(
        V3_06ATypedSidecarIntentPort()
    )
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)
    return proof_identifiers


@prefect.task(
    # The same pinned task-run-name discipline as the three sole tasks
    # above: the exact frozen distinct 06D literal pins the persisted
    # task-run name with no generated suffix, so the 06D reader
    # assertions stay exact.
    name=FIXTURE_06D_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06D_FLOW_AND_TASK_NAME,
)
def typed_sidecar_prepare_completion_task(
    port: V3_06ATypedSidecarIntentPort,
) -> tuple:
    # The sole 06D task: one typed proof-gated prepare-completion
    # application-port invocation whose only result is the fixed
    # three-field classification tuple — the c3c typed disposition
    # value plus the committed sequence-2 checkpoint id and semantic
    # fingerprint for the committed disposition, fixed empty literals
    # for every zero-write disposition. Terminal COMPLETED/FAILED
    # states are operational evidence only and no semantic outcome is
    # created, validated, promoted, or inferred.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    completion_outcome = port.complete_prepare()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return completion_outcome


@prefect.flow(
    name=FIXTURE_06D_FLOW_AND_TASK_NAME,
    # The second deliberate result-persistence opt-in of this fixture,
    # with exactly the 06C rationale: the pinned runtime keeps flow
    # returns in memory by default, so only this 06D flow persists its
    # result — the fixed safe classification/identifier tuple — through
    # the pinned result store beneath the run-owned PREFECT_HOME, which
    # is the one bounded channel the executor's post-run client read
    # observes. The minted proof, its verifier capability, the
    # completion request, and the full c3c result object are never
    # persisted or read back; the 06A/06B flows keep the default and
    # persist nothing.
    persist_result=True,
)
def v3_06d_complete_prepare_flow() -> tuple:
    # The dedicated additive 06D flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, the
    # frozen distinct name so the 06A/06B/06C reader assertions stay
    # exact, and the sole task's fixed safe classification tuple as the
    # flow's own return value. The minted proof, its capability, the
    # completion request, and the full c3c result never leave the
    # task's process memory: only the fixed safe tuple crosses the
    # flow boundary — the one permitted bounded persisted result.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    completion_outcome = typed_sidecar_prepare_completion_task(
        V3_06ATypedSidecarIntentPort()
    )
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)
    return completion_outcome


@prefect.task(
    # The same pinned task-run-name discipline as the four sole tasks
    # above: the exact frozen distinct 06E literal pins the persisted
    # task-run name with no generated suffix, so the 06E reader
    # assertions stay exact.
    name=FIXTURE_06E_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06E_FLOW_AND_TASK_NAME,
)
def typed_sidecar_spawn_intent_task(
    port: V3_06ATypedSidecarIntentPort,
) -> tuple:
    # The sole 06E task: one typed proof-gated spawn-intent
    # application-port invocation whose only result is the fixed
    # three-field classification tuple — the C4A typed disposition
    # value plus the committed sequence-3 checkpoint id and semantic
    # fingerprint for the committed disposition, fixed empty literals
    # for every zero-write disposition. Terminal COMPLETED/FAILED
    # states are operational evidence only and no semantic outcome is
    # created, validated, promoted, or inferred; no spawn execution
    # and no child DomainJob exists anywhere in this path.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    spawn_outcome = port.issue_spawn_intent()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return spawn_outcome


@prefect.flow(
    name=FIXTURE_06E_FLOW_AND_TASK_NAME,
    # The third deliberate result-persistence opt-in of this fixture,
    # with exactly the 06C/06D rationale: the pinned runtime keeps flow
    # returns in memory by default, so only this 06E flow persists its
    # result — the fixed safe classification/identifier tuple — through
    # the pinned result store beneath the run-owned PREFECT_HOME, which
    # is the one bounded channel the executor's post-run client read
    # observes. The minted proof, its verifier capability, the
    # completion request, the original completion object and its
    # capability, the C4A request, and the full C4A result object are
    # never persisted or read back; the 06A/06B flows keep the default
    # and persist nothing.
    persist_result=True,
)
def v3_06e_issue_spawn_intent_flow() -> tuple:
    # The dedicated additive 06E flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, the
    # frozen distinct name so every earlier reader assertion stays
    # exact, and the sole task's fixed safe classification tuple as the
    # flow's own return value. The proof, the completion, and the C4A
    # result never leave the task's process memory: only the fixed
    # safe tuple crosses the flow boundary — the one permitted bounded
    # persisted result.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    spawn_outcome = typed_sidecar_spawn_intent_task(
        V3_06ATypedSidecarIntentPort()
    )
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)
    return spawn_outcome


@prefect.task(
    # The same pinned task-run-name discipline as the five sole tasks
    # above: the exact frozen distinct 06F literal pins the persisted
    # task-run name with no generated suffix, so the 06F reader
    # assertions stay exact.
    name=FIXTURE_06F_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06F_FLOW_AND_TASK_NAME,
)
def typed_sidecar_spawn_attempt_task(
    port: V3_06ATypedSidecarIntentPort,
) -> tuple:
    # The sole 06F task: one typed proof-gated spawn-attempt-request
    # application-port invocation whose only result — on the success
    # row alone — is the fixed four-field safe tuple: the fixed
    # ``requested`` classification plus the three minimum non-secret
    # durable request identifiers (attempt id, semantic fingerprint,
    # and selected unit id). Terminal COMPLETED/FAILED states are
    # operational evidence only and no semantic outcome is created,
    # validated, promoted, or inferred; no provider call, no external
    # spawn, no child DomainJob, and no sequence-4 or later row
    # exists anywhere in this path. The fence row raises the unchanged
    # typed rejection and terminates FAILED with no retry.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    attempt_outcome = port.request_spawn_attempt()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return attempt_outcome


@prefect.flow(
    name=FIXTURE_06F_FLOW_AND_TASK_NAME,
    # The fourth deliberate result-persistence opt-in of this fixture,
    # with exactly the 06C/06D/06E rationale: the pinned runtime keeps
    # flow returns in memory by default, so only this 06F flow
    # persists its result — the fixed safe classification/identifier
    # tuple — through the pinned result store beneath the run-owned
    # PREFECT_HOME, which is the one bounded channel the executor's
    # post-run client read observes. The minted proof, its verifier
    # capability, the completion request, the original completion
    # object and its capability, the C4A request and result objects,
    # the C4B1 request value, the minted persistence command, and the
    # full record are never persisted or read back; the 06A/06B flows
    # keep the default and persist nothing.
    persist_result=True,
)
def v3_06f_request_spawn_attempt_flow() -> tuple:
    # The dedicated additive 06F flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, the
    # frozen distinct name so every earlier reader assertion stays
    # exact, and the sole task's fixed safe classification tuple as
    # the flow's own return value. The proof, the completion, the C4A
    # result, the C4B1 request, and the record never leave the task's
    # process memory: only the fixed safe tuple crosses the flow
    # boundary — the one permitted bounded persisted result.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    attempt_outcome = typed_sidecar_spawn_attempt_task(
        V3_06ATypedSidecarIntentPort()
    )
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)
    return attempt_outcome


@prefect.task(
    # The same pinned task-run-name discipline as the six sole tasks
    # above: the exact frozen distinct 06G literal pins the persisted
    # task-run name with no generated suffix, so the 06G reader
    # assertions stay exact.
    name=FIXTURE_06G_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06G_FLOW_AND_TASK_NAME,
)
def typed_sidecar_spawn_provider_outcome_task(
    port: V3_06ATypedSidecarIntentPort,
) -> tuple:
    # The sole 06G task: one typed proof-gated spawn-provider-outcome
    # application-port invocation whose only result is the fixed
    # seven-field safe tuple: the durable outcome state classification,
    # the fixed replay classification, the three minimum
    # non-secret durable identifiers (attempt id, selected unit id,
    # authorization id), and the fixed proof classification pair of the
    # additive V3-06I read-only terminal-proof step (terminal
    # proof-source value plus accepted/rejected disposition — never a
    # proof object, capability, or full record). Terminal
    # COMPLETED/FAILED states are
    # operational evidence only and no semantic outcome is created,
    # validated, promoted, or inferred; the one provider call is the
    # hermetic in-memory stub's, no external spawn exists, no child
    # DomainJob is created, and no sequence-4 or later row exists
    # anywhere in this path. The boundary's fixed fail-closed drift
    # checks alone terminate the task FAILED with no retry.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    provider_outcome = port.spawn_provider_outcome()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return provider_outcome


@prefect.flow(
    name=FIXTURE_06G_FLOW_AND_TASK_NAME,
    # The fifth deliberate result-persistence opt-in of this fixture,
    # with exactly the 06C/06D/06E/06F rationale: the pinned runtime
    # keeps flow returns in memory by default, so only this 06G flow
    # persists its result — the fixed safe classification/identifier
    # tuple — through the pinned result store beneath the run-owned
    # PREFECT_HOME, which is the one bounded channel the executor's
    # post-run client read observes. The minted proof, the completion,
    # the C4A result, the C4B1 record, both executor request values,
    # the stub provider, the typed evidence, and the full outcome
    # records are never persisted or read back; the 06A/06B flows keep
    # the default and persist nothing.
    persist_result=True,
)
def v3_06g_spawn_provider_outcome_flow() -> tuple:
    # The dedicated additive 06G flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, the
    # frozen distinct name so every earlier reader assertion stays
    # exact, and the sole task's fixed safe classification tuple as the
    # flow's own return value. The proof, the completion, the C4A
    # result, the C4B1 record, the executor requests, the stub, the
    # evidence, and the outcome records never leave the task's process
    # memory: only the fixed safe tuple crosses the flow boundary —
    # the one permitted bounded persisted result.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    provider_outcome = typed_sidecar_spawn_provider_outcome_task(
        V3_06ATypedSidecarIntentPort()
    )
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)
    return provider_outcome


@prefect.task(
    # The same pinned task-run-name discipline as the seven sole tasks
    # above: the exact frozen distinct 06H literal pins the persisted
    # task-run name with no generated suffix, so the 06H reader
    # assertions stay exact.
    name=FIXTURE_06H_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_06H_FLOW_AND_TASK_NAME,
)
def typed_sidecar_spawn_provider_reconciliation_task(
    port: V3_06ATypedSidecarIntentPort,
) -> tuple:
    # The sole 06H task: one typed proof-gated spawn-provider-
    # reconciliation application-port invocation whose only result is
    # the fixed seven-field safe tuple: the disposition classification,
    # the durable observation state classification, the three
    # minimum non-secret durable identifiers (attempt id,
    # authorization id, observation id), and the fixed proof
    # classification pair of the additive V3-06I read-only
    # terminal-proof steps (terminal proof-source value plus
    # accepted/rejected disposition — never a proof object,
    # capability, or full record). Terminal COMPLETED/FAILED
    # states are operational evidence only and no semantic outcome is
    # created, validated, promoted, or inferred; the one reconcile
    # query is the hermetic in-memory reconcile-only stub's read-only
    # lookup, no spawn exists anywhere in the reconciliation path, no
    # child DomainJob is created, and no sequence-4 or later row
    # exists anywhere in this path. The boundary's fixed fail-closed
    # drift checks alone terminate the task FAILED with no retry.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_ENTRY)
    outcome_reconciliation = port.reconcile_spawn_provider_outcome()
    # Fixed success event: the port method returned without raising.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_PORT_SUCCESS_RETURN)
    # Fixed successful boundary: the task function body completed
    # after its port invocation and success marker; the marker is
    # written immediately before the task function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_TASK_FUNCTION_RETURN)
    return outcome_reconciliation


@prefect.flow(
    name=FIXTURE_06H_FLOW_AND_TASK_NAME,
    # The sixth deliberate result-persistence opt-in of this fixture,
    # with exactly the 06C/06D/06E/06F/06G rationale: the pinned
    # runtime keeps flow returns in memory by default, so only this
    # 06H flow persists its result — the fixed safe
    # classification/identifier tuple — through the pinned result
    # store beneath the run-owned PREFECT_HOME, which is the one
    # bounded channel the executor's post-run client read observes.
    # The minted proof, the completion, the C4A result, the C4B1
    # record, the executor request, both stub ports, the typed
    # evidence values, the minted reconciliation request and its
    # one-use capability, and the full records are never persisted or
    # read back; the 06A/06B flows keep the default and persist
    # nothing.
    persist_result=True,
)
def v3_06h_spawn_provider_reconciliation_flow() -> tuple:
    # The dedicated additive 06H flow: no parameters, the same one
    # typed test-owned port object injected into its sole task, the
    # frozen distinct name so every earlier reader assertion stays
    # exact, and the sole task's fixed safe classification tuple as
    # the flow's own return value. The proof, the completion, the C4A
    # result, the C4B1 record, the executor request, the stub ports,
    # the evidence values, the reconciliation request, and the full
    # records never leave the task's process memory: only the fixed
    # safe tuple crosses the flow boundary — the one permitted
    # bounded persisted result.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_ENTRY)
    outcome_reconciliation = typed_sidecar_spawn_provider_reconciliation_task(
        V3_06ATypedSidecarIntentPort()
    )
    # Fixed successful boundary: the sole task call returned in the
    # flow; the marker is written immediately before the flow
    # function returns.
    _record_replay_stage_marker(_REPLAY_STAGE_MARKER_FLOW_FUNCTION_RETURN)
    return outcome_reconciliation


# Replay-only stage trace, fixed event: the fixture module finished
# importing (this top-level statement runs exactly once per process,
# after every definition above is bound).
_record_replay_stage_marker(_REPLAY_STAGE_MARKER_MODULE_IMPORT)
