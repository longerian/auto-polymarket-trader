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

It also exposes the additive V3-04V3b2a read-only collect phase-effect
proof foundation in ``trader.application.sidecar_collect_effect_proof``:
the frozen public ``VerifySidecarCollectEffectRequest``, the derived
``SidecarCollectPublicationFact``/``SidecarCollectReceiptFact``/
``SidecarPhaseEffectProof`` values minted only through the
module-private verifier capability, the typed fixed-secret-safe
``SidecarPhaseEffectProofRejection``, the narrow read-only
``SidecarPhaseEffectProofSource`` Protocol over the strict occurrence,
C2a receipt, and C2b publication reads, and the one deterministic
``SidecarCollectPublicationVerifier``. A proof asserts only that every
output of every C2a receipt named by one exact persisted COLLECT INTENT
has an exact C2b COMMITTED publication fact; it grants no completion,
global-completeness, run-health, or production authority.

It also exposes the additive V3-04V3b2b one-step proof-gated COLLECT
completion boundary in ``trader.application.sidecar_collect_completion``:
the frozen public ``CompleteSidecarCollectRequest`` and
``SidecarCollectCompletionResult``/
``SidecarCollectCompletionDisposition`` values, the narrow
``SidecarCollectCompletionPort`` Protocol over the existing strict
sidecar repository ``get``/``append_checkpoint`` semantics, the typed
fixed-secret-safe ``SidecarCollectCommitUnknown`` unresolved-commit
failure, and the one ``SidecarCollectCompletionService`` that consumes
an exact genuine collect phase-effect proof (re-validated by the
private proof handoff at both request construction and service entry),
re-proves the current durable sequence-5 COLLECT INTENT binding, mints
the domain-separated completion idempotency identity, and attempts at
most one exact sequence-6 COLLECT ``COMPLETED`` append per invocation;
a committed result is minted only by the service over the complete
proven result semantics. The boundary is
pre-cutover and grants no phase-effect, next-intent, parent-finalization,
or production authority.

It also exposes the additive V3-04V3c2a deterministic PREPARE
assembler in ``trader.application.sidecar_prepare_assembler``: the
frozen public closed-version constants, the strict
content-addressed prepare facts (``PrepareSourceFact``,
``PrepareBlindPacketFact``, ``PrepareCandidateFact``,
``DailyReviewPrepareFactSet``, ``PrepareCandidateDisposition``), the
frozen ``AssembleSidecarPrepareManifestRequest``, the genuine
private-capability ``SidecarPrepareAssemblyResult``, the typed
fixed-secret-safe ``SidecarPrepareAssemblyRejection``, and the one
``assemble_sidecar_prepare_manifest`` operation that consumes the
V3-04V2a central route factory for the fixed Judge A/B roles and
deterministically mints the canonical work-plan bytes/digest, the
exact V3-04V3c1 manifest, and the exact C1 acceptance command — never
calling ``accept_prepare_manifest`` and performing no persistence or
external effect. The boundary is pre-cutover and grants no proof,
completion, checkpoint, SPAWN, or production authority.

It also exposes the additive V3-04V3c2b one-step PREPARE persistence
application boundary in
``trader.application.sidecar_prepare_persistence``: the narrow
``SidecarPreparePersistencePort`` Protocol over the existing strict
sidecar repository ``get``/``accept_prepare_manifest``/
``get_prepare_manifest`` semantics, the typed fixed-secret-safe
``SidecarPrepareCommitUnknown`` unresolved-commit failure, and the one
``SidecarPreparePersistenceService`` that accepts only an exact
genuine V3-04V3c2a assembly result (revalidated by the module-private
genuine-result handoff before any port call), reads the named
occurrence once, submits the result's exact existing C1 acceptance
command by identity at most once to the unchanged V3-04V3c1
transaction, returns the exact strictly reconstructed C1 record, and
resolves an unknown store outcome with at most one strict manifest read
that proves success only by the exact content-addressed c2a manifest.
The boundary is pre-cutover and grants no checkpoint, proof,
completion, SPAWN, or production authority.

It also exposes the additive V3-04V3c3a validated PREPARE fact
producer in ``trader.application.sidecar_prepare_fact_producer``: the
frozen public producer contract and capture schema constants, the
strict bounded request values (``PrepareSourceInventoryEntry``,
``PrepareCapturedSource``,
``ProduceDailyReviewPrepareFactsRequest``), the derived
content-addressed artifacts
(``PrepareDecisionSourceArtifact``,``PrepareBlindPacketArtifact``),
the frozen ``PrepareFactProductionResult``, the typed fixed-secret-safe
``SidecarPrepareFactProductionRejection``, and the one
``produce_daily_review_prepare_facts`` operation that authenticates an
explicitly injected bounded source inventory and its captured bytes,
derives cutoff-filtered hindsight-free decision-source and Judge A/B
blind-packet bytes, and mints exactly one genuine
``DailyReviewPrepareFactSet`` bound to the exact durable PREPARE
scene. The module-private genuine-fact-set validator is consumed by
the c2a assembler at the start of its public operation and exported
nowhere. The boundary is pre-cutover and performs no persistence,
assembly, acceptance, checkpoint, proof, completion, SPAWN, or
production effect.

It also exposes the additive V3-04V3c3b read-only PREPARE
effect-proof foundation in
``trader.application.sidecar_prepare_effect_proof``: the frozen
public proof-contract/replay-verifier version, fingerprint/id schema,
and id-prefix constants, the closed
``SidecarPrepareEffectVerifierIdentity``, the frozen
``VerifySidecarPrepareEffectRequest``, the strict bounded
``SidecarPrepareEffectEvidence`` bundle, the narrow read-only
``SidecarPrepareEffectProofSource`` Protocol over the strict
occurrence, committed C1 manifest-record tuple, and bounded evidence
reads, the derived ``SidecarPrepareSourceEffectFact``, the genuine
private-capability ``SidecarPrepareEffectProof``, the typed
fixed-secret-safe ``SidecarPrepareEffectProofRejection``, and the one
``SidecarPrepareEffectVerifier`` that replays the unchanged c3a
producer and c2a assembler inside the verifier and proves the
committed C1 manifest is their exact deterministic result over the
bounded bundle. A proof asserts only that narrow replay-equivalence
contract; it grants no sequence-2 completion, global-completeness
(#260), fairness/capacity (#229), run-health, or production
authority. The module-private genuine-proof validator for the future
separately contracted completion slice is exported nowhere.

It also exposes the additive V3-04V3c3c one-step proof-gated PREPARE
completion boundary in
``trader.application.sidecar_prepare_completion``: the frozen public
completion idempotency-key schema/prefix constants, the frozen
``CompleteSidecarPrepareRequest`` and
``SidecarPrepareCompletionResult``/
``SidecarPrepareCompletionDisposition`` values, the narrow
``SidecarPrepareCompletionPort`` Protocol over the existing strict
sidecar repository ``get``/``append_checkpoint`` semantics, the typed
fixed-secret-safe distinctly named
``SidecarPrepareCompletionCommitUnknown`` unresolved-commit failure,
and the one ``SidecarPrepareCompletionService`` that consumes an
exact genuine prepare effect proof (re-validated by the c3b private
handoff at both request construction and service entry), re-proves
the current durable sequence-1 PREPARE INTENT scene bound by the
proof and its one committed C1 manifest, mints the
domain-separated completion idempotency identity with the fixed
three-entry proof/manifest/work-plan evidence, and attempts at most
one exact sequence-2 PREPARE ``COMPLETED`` append per invocation; a
committed result is minted only by the service over the complete
proven result semantics. The boundary is pre-cutover and grants no
phase effect, sequence-3 SPAWN, next-phase, parent-finalization,
#260/#229, or production authority.

It also exposes the additive V3-04V3c4a durable sequence-3 SPAWN
INTENT foundation in ``trader.application.sidecar_spawn_intent``: the
frozen public descriptor contract version, spawn-unit/descriptor and
spawn-intent key schema/prefix constants, the pure content-addressed
``SidecarSpawnUnitDescriptor``/``SidecarSpawnIntentDescriptor`` values
(zero execution authority; direct construction and copying stay
legal), the frozen ``IssueSidecarSpawnIntentRequest`` and
``SidecarSpawnIntentResult``/``SidecarSpawnIntentDisposition``
values, the narrow ``SidecarSpawnIntentIssuancePort`` Protocol over
the existing strict sidecar repository ``get``/``append_checkpoint``
semantics, the typed fixed-secret-safe distinctly named
``SidecarSpawnIntentCommitUnknown`` unresolved-commit failure, and
the one ``SidecarSpawnIntentIssuanceService`` that consumes an exact
genuine committed V3-04V3c3c completion (revalidated through c3c's
own constructor and one-object capability invariants at request
construction and service entry), derives the canonical descriptor and
the domain-separated operation/idempotency keys, and attempts at most
one exact sequence-3 SPAWN ``INTENT`` append per invocation. A
committed result is minted only by the service over the complete
proven result semantics. The boundary records intent only: it spawns
no work, creates no child job or task row, and grants no execution,
sequence-4, #260/#229, parent-finalization, or production authority.

It also exposes the additive V3-04V3c4b1 durable one-unit spawn-attempt
request foundation in
``trader.application.sidecar_spawn_attempt_request``: the frozen
``RequestSidecarSpawnAttempt`` (the exact genuine committed c4a result,
the one-based unit ordinal, the positive expected attempt count, the
exact UTC requested time, and the repr-excluded claim token), the
narrow ``SidecarSpawnAttemptPersistencePort`` Protocol over the two new
strict repository semantics ``record_spawn_attempt``/
``get_spawn_attempt``, the typed fixed-secret-safe distinctly named
``SidecarSpawnAttemptCommitUnknown`` unresolved store-commit failure,
and the one ``SidecarSpawnAttemptRequestService`` that revalidates the
genuine c4a result at request construction and service entry, selects
exactly one descriptor unit by its one-based global ordinal, derives
the complete ``REQUESTED`` request semantics through the c4b1
persistence contract's single-sourced builder, mints the one
module-private one-object persistence command, records it at most
once, and resolves an uncertain store commit with at most one strict
read that succeeds only for the exact original request. The c4b1
persistence value handoffs (the pure content-addressed request value,
the public record read handoff, and the schema/prefix constants) are
re-exported from ``trader.persistence.sidecar_spawn_attempt_request``.
The boundary persists one request fact only: it performs no external
spawn, records no provider outcome or handle, creates no child
``DomainJob``, appends no sequence-4 row, iterates no batch, and
grants no execution, #260/#229, parent-finalization, or production
authority.

It also exposes the additive V3-04V3c4b2 provider-neutral one-unit
spawn executor/outcome adapter in
``trader.application.sidecar_spawn_provider_outcome``: the frozen
``ExecuteSidecarSpawnAttempt`` (the exact durable c4b1 ``REQUESTED``
record, the positive current parent attempt count, the exact UTC
dispatch time, and the repr-excluded claim token), the narrow
``SidecarSpawnProviderPort`` Protocol exposing exactly one immutable
provider binding and one ``spawn`` call, the typed closed
``SidecarSpawnProviderEvidence``/``SidecarSpawnProviderDecision``
contract (accepted evidence carries one bounded external handle;
rejected and unknown carry none; no message, payload, transcript,
path, URL, credential, or metadata bag exists), the typed
``SidecarSpawnProviderTimeout``/``SidecarSpawnProviderCancelled``
signals, the fixed secret-safe
``SidecarSpawnProviderAttemptCommitUnknown`` and
``SidecarSpawnProviderOutcomeCommitUnknown`` unresolved-commit
failures, and the one ``SidecarSpawnProviderExecutor`` that proves the
supplied c4b1 record with exactly one strict equality read, builds the
one deterministic provider-neutral request from committed values and
the injected binding alone, crosses the durable pre-call authorization
boundary at most once, calls ``spawn`` zero or one times only through
the fresh authorization's single-use dispatch capability, maps exact
typed evidence — and every exception, timeout, cancellation, wrong
return type, or malformed/mismatched echo — to one immutable
``ACCEPTED``/``REJECTED``/``UNKNOWN`` outcome fact, and resolves each
uncertain commit with at most one strict read. A replayed or
unresolved authorization makes zero provider calls and appends at most
one ``UNKNOWN/restart_unresolved`` containment fact that is never
rewritten; exactly-once external effects are never claimed. The c4b2
persistence value handoffs (the provider-neutral binding, request,
authorization, grant, and outcome values plus the closed unknown-reason
vocabulary and schema constants) are re-exported from
``trader.persistence.sidecar_spawn_provider_outcome``.

It also exposes the additive V3-04V3c4b3a provider-neutral one-unit
spawn reconciliation truth boundary in
``trader.application.sidecar_spawn_provider_reconciliation``: the
authority-bearing one-object ``ReconcileSidecarSpawnOutcome`` request
minted only by the module-private mint over one exact durable c4b2
attempt/outcome pair, the narrow read-only
``SidecarSpawnProviderReconciliationPort`` Protocol exposing exactly
one immutable reconciliation binding (the sole supported
``provider_idempotency_key_v1`` lookup contract) and one
``reconcile`` call with no spawn or mutation method, the typed closed
``SidecarSpawnProviderReconciliationEvidence``/
``SidecarSpawnProviderReconciliationDecision`` contract, the typed
``SidecarSpawnProviderReconciliationTimeout``/
``SidecarSpawnProviderReconciliationCancelled`` signals, the fixed
secret-safe ``SidecarSpawnProviderReconciliationCommitUnknown``
unresolved-commit failure, the closed
``SidecarSpawnProviderReconciliationDisposition``/
``SidecarSpawnProviderReconciliationResult`` (which carries no
effect-proof capability), and the one
``SidecarSpawnProviderReconciliationService`` that strict-reads the
exact c4b2 pair, returns an already-terminal original or an existing
terminal observation with zero queries and zero writes, performs at
most one provider query through the private one-use capability,
normalizes every ambiguous provider event to one immutable ``UNKNOWN``
observation, and appends at most once. The c4b3a persistence value
handoffs (the reconciliation binding, lookup contract, canonical
request, observation record, unknown-reason vocabulary, and schema
constants) are re-exported from
``trader.persistence.sidecar_spawn_provider_reconciliation``.

It also exposes the additive V3-04V3c4b3b terminal per-unit
spawn-effect proof boundary in
``trader.application.sidecar_spawn_effect_proof``: the frozen public
proof-contract/verifier version, fingerprint/id schema, and id-prefix
constants, the closed
``SidecarSpawnEffectVerifierIdentity``/``SidecarSpawnEffectProofSource``/
``SidecarSpawnEffectDisposition`` vocabularies, the frozen
``VerifySidecarSpawnEffectRequest`` (two pure c4b2 expectation
records with zero authority), the narrow read-only
``SidecarSpawnEffectProofReadSource`` Protocol over exactly the
existing strict c4b2 attempt/outcome and bounded c4b3a history reads,
the genuine private-capability ``SidecarSpawnEffectProof``, the typed
fixed-secret-safe ``SidecarSpawnEffectProofRejection``, and the one
``SidecarSpawnEffectVerifier`` that strict-reads the exact durable
scene — each method exactly once, in order — and mints one immutable
content-addressed proof only from terminal original truth (an
``ACCEPTED``/``REJECTED`` original with exactly empty history) or
terminal reconciled truth (an original ``UNKNOWN`` closed by exactly
one terminal observation after zero or more ``UNKNOWN`` rows).
``accepted`` proves only that the exact provider request for the
exact selected spawn unit was accepted with the exact justified
external handle; ``rejected`` is the distinct no-spawn-effect proof
carrying no handle. The module-private genuine-proof validator for
the future separately reviewed sequence-4 slice is exported nowhere.
The boundary grants no provider query, spawn call, write,
sequence-4, child-job, AgentResult, completeness (#260), GREEN, or
production authority.

It also exposes the additive V3-04V3c4c1 descriptor-scoped
terminal-proof inventory in
``trader.application.sidecar_spawn_terminal_inventory``: the frozen
public inventory/verifier contract versions, fingerprint/id schema
and id-prefix constants, the fixed verification cardinality-limit
constants, the closed
``SidecarSpawnTerminalInventoryClassification``
(``all_accepted``/``rejected_units``/``empty``), the frozen
``VerifySidecarSpawnTerminalInventoryRequest`` (one exact genuine
committed c4a spawn-intent result plus one bounded tuple of genuine
c4b3b terminal proofs, in any permutation), the narrow read-only
``SidecarSpawnTerminalInventoryReadSource`` Protocol over exactly the
existing strict occurrence read and the three existing c4b2/c4b3a
reads, the typed fixed-secret-safe
``SidecarSpawnTerminalInventoryRejection``, and the one
``SidecarSpawnTerminalInventoryVerifier`` that prevalidates shape,
cardinality, genuineness, and the complete lineage matrix, proves the
current chain ends at exactly the sequence-3 SPAWN INTENT prefix,
re-verifies every proof in canonical descriptor order through the
unchanged c4b3b verifier over this same source, and mints one
immutable content-addressed ``SidecarSpawnTerminalInventory`` with a
private object-bound capability. Any rejected unit blocks successful
SPAWN completion eligibility; no classification appends sequence 4,
grants dispatch, proves child success, or implies AgentResult
validity, #260 completeness/GREEN, or #229 fairness. The
module-private genuine-inventory validator for the future separately
reviewed sequence-4 slice is exported nowhere.

It also exposes the additive V3-04V3c4c2 current-parent-fenced SPAWN
completion boundary in
``trader.application.sidecar_spawn_completion``: the frozen public
completion idempotency-key schema/prefix constants, the frozen
``CompleteSidecarSpawnRequest`` and
``SidecarSpawnCompletionResult``/
``SidecarSpawnCompletionDisposition`` values, the narrow
``SidecarSpawnCompletionPort`` Protocol over exactly the existing
strict occurrence and c4b2/c4b3a reads plus the existing strict
``append_checkpoint`` transaction, the typed fixed-secret-safe
``SidecarSpawnCompletionRejection`` and distinctly named
``SidecarSpawnCompletionCommitUnknown`` failures, and the one
``SidecarSpawnCompletionService`` that consumes an exact genuine
c4c1 terminal inventory (revalidated by the c4c1 private handoff at
request construction and service entry), enforces the closed
nonempty-all-accepted policy with zero-IO blockers for rejected-unit
and empty inventories, re-proves the durable scene, the complete
expected sequence-1/2/3 prefix, and — at exact prefix 3 or candidate
prefix 4 — every per-unit terminal proof through the unchanged c4b3b
verifier over the same port, mints the domain-separated completion
idempotency identity with the fixed three-entry
inventory/descriptor/intent evidence, and attempts at most one exact
sequence-4 SPAWN ``COMPLETED`` append per invocation; a committed
result is minted only by the service over the complete proven result
semantics. This completes only the descriptor-relative acceptance
boundary: it grants no child execution, AgentResult/output validity,
global-completeness (#260), GREEN, fairness (#229), or production
authority.

It also exposes the additive V3-04V3d1 prospective child-job
specification projection in
``trader.application.sidecar_child_job_spec``: the frozen spec
contract/job-type constants, the four domain-separation schema
constants with their three fixed id prefixes, the typed
fixed-secret-safe ``SidecarChildJobSpecRejection``, the immutable
content-addressed ``SidecarChildJobSpec`` value carrying the
prospective V3-02 ``JobIdentity`` plus the exact occurrence/parent,
descriptor, inventory, sequence-4 checkpoint, c4a unit, c4b3b proof,
and justified accepted handle, and the one pure
``project_sidecar_child_job_specs(completion)`` function that consumes
exactly one genuine committed c4c2 completion (revalidated through
the c4c2 module-private genuine-result handoff at entry) and returns
one spec per canonical descriptor unit in ordinal order. The output is
pure data, not authority to create a job: no ``DomainJob`` is
constructed, written, claimed, scheduled, admitted, started,
retried, or completed, no Agent call/result/output is validated, no
schedule/deadline/attempts/capacity/retry policy is chosen, and the
projection performs zero port calls and zero IO. The consumed c4c2
private validation handoff stays module-private and is exported
nowhere.

It also exposes the additive V3-04V3d3b pure child-binding evidence
codec in ``trader.application.sidecar_child_binding_evidence``: the
frozen codec contract version, the four distinct domain-separation
payload markers, the structural bounds, the typed fixed-secret-safe
``SidecarChildBindingEvidenceRejection``, the immutable
``SidecarChildBindingCanonicalPayload`` bytes-plus-digest value and
the plain structural ``SidecarChildBindingRowStructure``/
``SidecarChildBindingEvidenceStructure`` results, the four pure
canonical encoders (whole-batch source payload from one genuine
committed c4c2 completion revalidated through the existing private
handoff invoked via the unchanged c4d1 projector, per-unit child
input payload embedding the accepted handle as a named scalar,
complete ``DomainJob`` snapshot bytes, and the envelope decision
record over caller-supplied untrusted policy text), and the one
detached ``validate_sidecar_child_binding_evidence_rows(completion,
rows)`` structural validator that reprojects from the genuine
completion, decodes every BLOB independently under the strict
canonical UTF-8 JSON profile, checks all four digests and every
redundant column, and returns a plain structural result or ``None``.
The codec creates no child job, binding row, durable resolver,
repository transaction, runtime action, or write authority: it
recognizes no policy marker as authorized, chooses no times, attempts,
admission, or input-ref policy, performs zero port calls and zero IO,
and the consumed c4c2 private validation handoff stays module-private
and is exported nowhere.

It also exposes the additive V3-04V3d3c1 persisted child-binding
structural read composition in
``trader.application.sidecar_child_binding_structural_read``: the
narrow one-method ``SidecarChildBindingStructuralReadPort`` Protocol
over the one read-only repository seam, and the one
``read_sidecar_child_binding_structural_evidence(port, completion)``
function that revalidates exactly one genuine committed c4c2
completion through the unchanged c4d1/d3b genuine-source handoff,
reads strictly by the occurrence id derived from that projection, and
hands the untrusted persisted rows to the existing d3b pure structural
validator. An absent row set returns ``None``; a present but
incomplete or invalid set is typed fixed-text corruption and never
absence or a shorter prefix. The result is UNTRUSTED / STRUCTURAL
evidence of one consistent read view only — not a durable registration
verdict, exact replay resolver, current-head/claim/lease proof,
authorized policy, admission, schedulability, child success, parent
success, or run GREEN claim — and the composition creates no binding
or job row, exposes no write API, and performs no provider, Agent,
clock, or network call.

It also exposes the additive V3-04V3d3c2 durable parent and
sequence-4 read-only chain proof composition in
``trader.application.sidecar_parent_sequence4_proof``: the narrow
one-method ``SidecarParentSequence4ProofPort`` Protocol over the one
read-only durable parent scene repository seam, the closed
``SidecarParentSequence4SourceMode`` classification, the plain
immutable ``SidecarParentSequence4SourceProof`` value, and the one
``prove_sidecar_parent_sequence4_source(port, completion)`` function
that revalidates exactly one genuine committed c4c2 completion
through the unchanged c4d1/c4c2 genuine-source handoff, performs
exactly one repository read by the derived occurrence id, and
independently compares the persisted sequence-4 row — recorded
metadata included — plus the immutable parent lineage to the genuine
source. The returned proof distinguishes the current head 4 from a
historical slot under a complete valid head 5–8 and exposes the
strictly decoded current parent status/attempt/lease as observations
of that one completed read view only: it is never new-write
permission, exact replay, registered children, schedulable, child
success, parent finish, or run GREEN, a short prefix or a different
source is typed fixed-text corruption and never a partial value, and
the composition creates no binding or job row, exposes no write API,
and performs no provider, Agent, clock, or network call.

It also exposes the additive V3-04V3d3c3 persisted child-job chain
read-only proof composition in
``trader.application.sidecar_child_chain_proof``: the narrow
one-method ``SidecarChildChainProofPort`` Protocol over the one
read-only durable child-chain scene repository seam, the plain
immutable bounded-observation values
``SidecarChildChainObservation``/``SidecarChildChainSourceProof``,
and the one ``prove_sidecar_child_job_chains(port, completion)``
function that revalidates exactly one genuine committed c4c2
completion through the unchanged c4d1/c4c2 genuine-source handoff,
performs exactly one repository read by the derived occurrence id,
proves the complete binding batch through the existing d3b structural
validator, and proves per child that the ledger is anchored at the
exact initial SCHEDULED ``DomainJob`` snapshot encoded in its binding
with exact 1..n sequences, gapless snapshot continuity, and a head
equal to the current strictly decoded projection. The returned proof
carries only bounded per-child observations of that one completed
read view — a later valid status is never child success,
schedulability, output validity, or policy authorization, and no
status becomes a parent finish or run GREEN decision. An absent
binding set over a successfully read registered occurrence returns
``None``; a present but partial, invalid, cross-wired, or oversized
batch is typed fixed-text corruption and never absence or a truncated
proof. The composition reads no parent chain, joins no d3c1/d3c2 read
transaction into an alleged atomic parent/child snapshot, creates no
binding or job row, exposes no write API, and performs no provider,
Agent, clock, or network call.

It also exposes the additive V3-04V3d3c4a unified parent, binding,
and child structural read proof composition in
``trader.application.sidecar_unified_structural_proof``: the narrow
one-method ``SidecarUnifiedStructuralProofPort`` Protocol over the one
read-only durable unified scene repository seam, the plain immutable
``SidecarUnifiedStructuralSourceProof`` value, and the one
``prove_sidecar_unified_structural_view(port, completion)`` function
that revalidates exactly one genuine committed c4c2 completion
through the unchanged c4d1/c4c2 genuine-source handoff, performs
exactly one repository read by the derived occurrence id — one
``BEGIN``/``COMMIT`` read transaction already covering every parent,
checkpoint, binding, and child query — and proves the immutable
parent identity and registration fingerprint, the complete carried
sequence-1/2/3 lineage with recorded predecessor metadata, the
persisted sequence-4 row down to recorded metadata, the complete
binding batch through the existing d3b structural validator, and each
child ledger's anchor at its binding-encoded exact initial SCHEDULED
snapshot with head-equals-projection agreement, reusing the existing
c2/c3 pure checks rather than duplicating a weaker codec. The
returned proof distinguishes the current head 4 from a historical
slot under a complete valid head 5–8 and carries only bounded parent
and per-child observations of that one completed read view: it is
never durable all-unit registration, exact replay, current ownership,
a claim/lease write fence, envelope/input/deadline/max-attempts
policy, admission or schedulability, child success, parent finish, or
run GREEN, and a completed read view provides no fence against a
writer committing afterward. An absent binding set over a
successfully read registered occurrence returns ``None``; every
present failure is typed fixed-text corruption and never absence. The
composition never calls the d3c1, d3c2, or d3c3 public readers in
sequence, joins no separately committed results into an alleged
single snapshot, creates no binding or job row, exposes no write API,
and performs no provider, Agent, clock, or network call.

It also exposes the additive V3-04V3e1a occurrence-scoped PREPARE/
SPAWN evidence audit composition in
``trader.application.sidecar_prepare_spawn_audit``: the narrow
one-method ``SidecarPrepareSpawnAuditPort`` Protocol over the one
read-only durable prepare/spawn audit scene repository seam, the plain
immutable redacted ``SidecarPrepareSpawnAuditObservation`` value with
its closed ``SidecarPrepareSpawnAuditClassification`` vocabulary, and
the one ``audit_sidecar_prepare_spawn_evidence(port, occurrence_id)``
function that performs exactly one repository read strictly by the
caller's occurrence id — one ``BEGIN``/``COMMIT`` read transaction
already covering the registration, parent projection and transition
ledger, complete checkpoint prefix, PREPARE manifest row, complete
spawn-attempt batch, and — per the V3-04V3e1b extension — the complete
occurrence-scoped c4b2 provider authorization/outcome and c4b3a
observation batches, and — per the V3-04V3e1c extension — the complete
occurrence-scoped frozen-v14 child registration/binding batch read in
the same one snapshot without one child ``jobs`` projection,
event-chain, or child input publication byte — and derives expected
work exclusively from the
strictly persisted validated manifest's ordered work items and tasks,
never from caller counts, a c4c2 completion object, parent status,
process exit, or an empty collection. The observation reports
``MISSING_PLAN`` for the two genuine manifest-absence shapes — the
valid sequence-1 prefix and, per the Codex scope correction, the
valid empty checkpoint prefix of a registered occurrence whose PREPARE
has not yet emitted its sequence-1 intent, with expected tasks unknown
either way —
``EXPECTED_SPAWN_MISSING`` while the durable SPAWN checkpoint evidence
has not reached its validated sequence-4 boundary,
``SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_DOWNSTREAM_UNPROVEN``
for a sequence-4 row whose exact phase evidence — the frozen c3c/c4a/
c4c2 mint tuples with the c4a spawn descriptor independently
re-derived from the read view's own manifest — re-proves against the
same read view **and** whose c4c1 terminal-inventory pair —
classification, canonical fingerprint bytes, fingerprint, and derived
id — is independently rebuilt from that same read view's own persisted
provider rows through the unchanged c4b3b terminal derivation and c4c1
canonical builders (trusting no caller-supplied genuine value, no
previously minted capability, and never the carried pair itself) and
equals the sequence-4-carried pair only after the completed rebuild,
while nothing is claimed about child registration, execution,
accepted outputs, delivery, or run completeness — with the e1c
refinement of that verified state into
``SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_ABSENT_
DOWNSTREAM_UNPROVEN`` for the verified pair with no binding rows (the
precise missing-registration-evidence observation, never a claim that
the provider call or registration did not occur) and
``SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_VERIFIED_
DOWNSTREAM_UNPROVEN`` for the complete unique binding batch that
exactly equals the batch freshly re-derived from the same read view's
validated manifest, checkpoint chain, provider facts, verified
inventory pair, and immutable parent snapshot through the unchanged
c4d1 specification, d4c1 policy-envelope, and d3b payload builders —
binding structure only, with the one writer-time ``registered_at``
validated as identical canonical batch metadata and never as a trust
anchor — and
``ZERO_EXPECTED_TASKS`` for the strictly valid empty manifest plan —
an observation, never a success; SQL/transaction uncertainty and every
present corruption — SPAWN evidence linked to another manifest, extra
or duplicate spawn units, any missing, extra, duplicate, orphan,
wrong-linked, reordered, repeated, unresolved-UNKNOWN, over-limit, or
forged provider or rebuilt-inventory fact, and any partial, extra,
duplicate, misordered, repeated-identity, wrong-source,
cross-occurrence, cross-unit, re-fingerprinted, forged-binding-id,
initial-snapshot-mismatch, unknown-version, over-limit, or
inconsistent-timestamp binding row included — are the
fail-visible ``READ_UNAVAILABLE`` and ``CORRUPT_OR_UNSUPPORTED``
observations,
never downgraded to absence. A malformed argument, a port without the
one read method, and an unregistered occurrence are the one typed
fixed-text request rejection. It is never a completion gate, GREEN, or
permission to continue work, never composes separately committed
public readers, creates no row, exposes no write API, and performs no
provider, Agent, clock, or network call.

It also exposes the additive V3-04V3d4b1 canonical child-input
content namespace and strict read-only resolver composition in
``trader.application.sidecar_child_input_content``: the frozen
version-1 reference grammar
``v3://child-inputs/sha256:<64 lowercase ascii hex>`` with its
internally derived fixed store path
``child-inputs/sha256/<first-two-hex>/<full-64-hex>.json``, the typed
fixed-secret-safe ``SidecarChildInputContentRejection``, the
immutable value-free-repr ``SidecarChildInputContent`` value, the one
pure ``derive_sidecar_child_input_content(completion, unit_ordinal)``
derivation that revalidates exactly one genuine committed c4c2
completion, reprojects the complete c4d1 spec set, selects exactly
one unit by its exact integer ordinal, and encodes exactly that
unit's d3b child input bytes, and the one composed
``resolve_sidecar_child_input_content(root, completion,
unit_ordinal, ref)`` read entry that derives everything from the
genuine source, proves the supplied reference is exactly the derived
canonical one, and delegates every filesystem fact to the narrow
read-only
``trader.persistence.sidecar_child_input_content_read`` seam. A
successful read is only an instant observation that the exact
canonical bytes were present and verified at that moment: never a
durable publication, commitment, registration, or authorization, and
the boundary publishes, writes, creates, repairs, or registers
nothing.

It also exposes the additive V3-04V3d4b2b1 private child-input
content root initializer/verifier in
``trader.application.sidecar_child_input_content_root``: exactly the
two public operations
``initialize_sidecar_child_input_content_root(root)`` and
``verify_sidecar_child_input_content_root(root)``, each accepting
only one explicit absolute root path, plus the frozen
value-only-repr ``SidecarChildInputContentRootIdentity`` and the
fixed record schema/name/identity-kind constants. Every filesystem
fact is delegated to the narrow private POSIX root-record seam
``trader.persistence.sidecar_child_input_content_root_store``:
initialization creates only a fresh private ``0700`` root, its exact
canonical versioned root record, and the two fixed ``0700``
namespace directories — or replays/completes an already initialized
root — and verification is strictly read-only. The slice writes no
child-input payload, publication intent, or commit record and can
never return a publication ``COMMITTED`` disposition; on Windows both
operations fail with the one fixed durability rejection before the
first filesystem mutation.

The isolated V3-04V3d4c1 source-bound child-envelope policy module
``trader.application.sidecar_child_envelope_policy`` is deliberately
NOT imported or re-exported here: the frozen ADR forbids any runtime,
scheduler, Product Control, CLI, UI, V2, or trading module from
importing it, and importing this package would execute this ``__init__``
— so consumers must import that module directly and every package-level
import fence keeps proving it stays unloaded by package import.

The isolated V3-04V3d4c2 atomic all-unit child registration module
``trader.application.sidecar_child_registration`` is likewise
deliberately NOT imported or re-exported here: it is the one narrow
write authority of that slice over the already-open isolated V3
store, the frozen ADR forbids any scheduler, runtime, Agent, Product
Control, CLI, UI, V2, or trading module from importing it, and
importing this package would execute this ``__init__`` — so consumers
must import that module directly, every package-level import fence
keeps proving it stays unloaded by package import, and the private
writer seam stays reachable only through the store factory's
private construction plumbing, with no public store accessor.

The isolated V3-04V3d4c3 exact registered-child claim module
``trader.application.sidecar_child_claim`` is likewise deliberately
NOT imported or re-exported here: it is the one narrow claim
authority of that slice over the already-open isolated V3 store and
the exact complete d4c2-registered batch, the frozen ADR forbids any
scheduler, runtime, Agent, Product Control, CLI, UI, V2, or trading
module from importing it, and importing this package would execute
this ``__init__`` — so consumers must import that module directly,
every package-level import fence keeps proving it stays unloaded by
package import, and the private writer seam stays reachable only
through the store factory's private construction plumbing, with no
public store accessor.

The isolated V3-04V3d4c4 exact registered-child START module
``trader.application.sidecar_child_start`` is likewise deliberately
NOT imported or re-exported here: it is the one narrow start
authority of that slice over the already-open isolated V3 store and
one exact explicitly named, previously registered and validly claimed
child of the exact complete d4c2-registered batch, the frozen ADR
forbids any scheduler, runtime, Agent, Product Control, CLI, UI, V2,
or trading module from importing it, and importing this package
would execute this ``__init__`` — so consumers must import that
module directly, every package-level import fence keeps proving it
stays unloaded by package import, and the private writer seam stays
reachable only through the store factory's private construction
plumbing, with no public store accessor.

The isolated V3-04V3d4c7a exact registered-child lease RENEW module
``trader.application.sidecar_child_renew`` is likewise deliberately
NOT imported or re-exported here: it is the one narrow owned-lease
renewal authority of that slice over the already-open isolated V3
store and one exact explicitly named, previously registered and
currently claimed-or-running child of the exact complete
d4c2-registered batch, the frozen ADR forbids any scheduler,
runtime, Agent, Product Control, CLI, UI, V2, or trading module from
importing it, and importing this package would execute this
``__init__`` — so consumers must import that module directly, every
package-level import fence keeps proving it stays unloaded by
package import, and the private writer seam stays reachable only
through the store factory's private construction plumbing, with no
public store accessor.

The isolated V3-04V3d4c7b exact registered-child pre-START RECLAIM
module ``trader.application.sidecar_child_reclaim`` is likewise
deliberately NOT imported or re-exported here: it is the one narrow
never-started lease-recovery authority of that slice over the
already-open isolated V3 store and one exact explicitly named,
previously registered, currently claimed child of the exact complete
d4c2-registered batch whose complete anchored history provably holds
no START event, the frozen ADR forbids any scheduler, runtime,
Agent, Product Control, CLI, UI, V2, or trading module from
importing it, and importing this package would execute this
``__init__`` — so consumers must import that module directly, every
package-level import fence keeps proving it stays unloaded by
package import, and the private writer seam stays reachable only
through the store factory's private construction plumbing, with no
public store accessor.

The isolated V3-04V3d4c7c exact registered-child never-STARTed
EXPIRE module ``trader.application.sidecar_child_expire`` is
likewise deliberately NOT imported or re-exported here: it is the
one narrow deadline-expiry authority of that slice over the
already-open isolated V3 store and one exact explicitly named,
previously registered, currently scheduled-or-claimed child of the
exact complete d4c2-registered batch whose complete anchored history
provably holds no START event, expired only at or after that child's
hard deadline through the unchanged V3-02 EXPIRE kernel with the
internally derived fixed ``DEADLINE_EXPIRED + TASK`` classification
from the redacted three-field command, the frozen ADR forbids any
scheduler, runtime, Agent, Product Control, CLI, UI, V2, or trading
module from importing it, and importing this package would execute
this ``__init__`` — so consumers must import that module directly,
every package-level import fence keeps proving it stays unloaded by
package import, and the private writer seam stays reachable only
through the store factory's private construction plumbing, with no
public store accessor.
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
from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA,
    SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
    SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA,
    SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION,
    SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
    SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA,
    SidecarChildBindingCanonicalPayload,
    SidecarChildBindingEvidenceRejection,
    SidecarChildBindingEvidenceStructure,
    SidecarChildBindingRowStructure,
    encode_sidecar_child_binding_envelope,
    encode_sidecar_child_binding_source_payload,
    encode_sidecar_child_input_payload,
    encode_sidecar_child_job_snapshot,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_binding_structural_read import (
    SidecarChildBindingStructuralReadPort,
    read_sidecar_child_binding_structural_evidence,
)
from trader.application.sidecar_child_chain_proof import (
    SidecarChildChainObservation,
    SidecarChildChainProofPort,
    SidecarChildChainSourceProof,
    prove_sidecar_child_job_chains,
)
from trader.application.sidecar_child_input_content import (
    SIDECAR_CHILD_INPUT_CONTENT_NAMESPACE_VERSION,
    SIDECAR_CHILD_INPUT_REF_PREFIX,
    SIDECAR_CHILD_INPUT_REF_SCHEMA,
    SIDECAR_CHILD_INPUT_STORE_SUBTREE,
    SidecarChildInputContent,
    SidecarChildInputContentRejection,
    derive_sidecar_child_input_content,
    resolve_sidecar_child_input_content,
)
from trader.application.sidecar_child_input_content_root import (
    SIDECAR_CHILD_INPUT_STORE_ROOT_IDENTITY_KIND,
    SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME,
    SIDECAR_CHILD_INPUT_STORE_ROOT_SCHEMA,
    SidecarChildInputContentRootIdentity,
    initialize_sidecar_child_input_content_root,
    verify_sidecar_child_input_content_root,
)
from trader.application.sidecar_child_job_spec import (
    SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION,
    SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA,
    SIDECAR_CHILD_JOB_SPEC_ID_PREFIX,
    SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA,
    SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX,
    SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA,
    SIDECAR_CHILD_JOB_TYPE,
    SidecarChildJobSpec,
    SidecarChildJobSpecRejection,
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_collect_completion import (
    SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
    CompleteSidecarCollectRequest,
    SidecarCollectCommitUnknown,
    SidecarCollectCompletionDisposition,
    SidecarCollectCompletionPort,
    SidecarCollectCompletionResult,
    SidecarCollectCompletionService,
)
from trader.application.sidecar_collect_effect_proof import (
    SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA,
    SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA,
    SIDECAR_COLLECT_PROOF_ID_SCHEMA,
    SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION,
    SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX,
    SidecarCollectPublicationFact,
    SidecarCollectPublicationVerifier,
    SidecarCollectReceiptFact,
    SidecarPhaseEffectProof,
    SidecarPhaseEffectProofRejection,
    SidecarPhaseEffectProofSource,
    SidecarPhaseEffectVerifierIdentity,
    VerifySidecarCollectEffectRequest,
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
from trader.application.sidecar_parent_sequence4_proof import (
    SidecarParentSequence4ProofPort,
    SidecarParentSequence4SourceMode,
    SidecarParentSequence4SourceProof,
    prove_sidecar_parent_sequence4_source,
)
from trader.application.sidecar_prepare_assembler import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
    DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION,
    AssembleSidecarPrepareManifestRequest,
    DailyReviewPrepareFactSet,
    PrepareBlindPacketFact,
    PrepareCandidateDisposition,
    PrepareCandidateFact,
    PrepareSourceFact,
    SidecarPrepareAssemblyRejection,
    SidecarPrepareAssemblyResult,
    assemble_sidecar_prepare_manifest,
)
from trader.application.sidecar_prepare_completion import (
    SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
    CompleteSidecarPrepareRequest,
    SidecarPrepareCompletionCommitUnknown,
    SidecarPrepareCompletionDisposition,
    SidecarPrepareCompletionPort,
    SidecarPrepareCompletionResult,
    SidecarPrepareCompletionService,
)
from trader.application.sidecar_prepare_effect_proof import (
    SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA,
    SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX,
    SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA,
    SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
    SidecarPrepareEffectEvidence,
    SidecarPrepareEffectProof,
    SidecarPrepareEffectProofRejection,
    SidecarPrepareEffectProofSource,
    SidecarPrepareEffectVerifier,
    SidecarPrepareEffectVerifierIdentity,
    SidecarPrepareSourceEffectFact,
    VerifySidecarPrepareEffectRequest,
)
from trader.application.sidecar_prepare_fact_producer import (
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    PrepareBlindPacketArtifact,
    PrepareCapturedSource,
    PrepareDecisionSourceArtifact,
    PrepareFactProductionResult,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareFactProductionRejection,
    produce_daily_review_prepare_facts,
)
from trader.application.sidecar_prepare_persistence import (
    SidecarPrepareCommitUnknown,
    SidecarPreparePersistencePort,
    SidecarPreparePersistenceService,
)
from trader.application.sidecar_prepare_spawn_audit import (
    SidecarPrepareSpawnAuditClassification,
    SidecarPrepareSpawnAuditObservation,
    SidecarPrepareSpawnAuditPort,
    audit_sidecar_prepare_spawn_evidence,
    audit_sidecar_prepare_spawn_evidence_full_batch,
)
from trader.application.sidecar_spawn_attempt_request import (
    RequestSidecarSpawnAttempt,
    SidecarSpawnAttemptCommitUnknown,
    SidecarSpawnAttemptPersistencePort,
    SidecarSpawnAttemptRequestService,
)
from trader.application.sidecar_spawn_completion import (
    SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
    CompleteSidecarSpawnRequest,
    SidecarSpawnCompletionCommitUnknown,
    SidecarSpawnCompletionDisposition,
    SidecarSpawnCompletionPort,
    SidecarSpawnCompletionRejection,
    SidecarSpawnCompletionResult,
    SidecarSpawnCompletionService,
)
from trader.application.sidecar_spawn_effect_proof import (
    SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX,
    SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA,
    SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
    SidecarSpawnEffectDisposition,
    SidecarSpawnEffectProof,
    SidecarSpawnEffectProofReadSource,
    SidecarSpawnEffectProofRejection,
    SidecarSpawnEffectProofSource,
    SidecarSpawnEffectVerifier,
    SidecarSpawnEffectVerifierIdentity,
    VerifySidecarSpawnEffectRequest,
)
from trader.application.sidecar_spawn_intent import (
    SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX,
    SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA,
    SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION,
    SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX,
    SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA,
    SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_UNIT_ID_PREFIX,
    SIDECAR_SPAWN_UNIT_ID_SCHEMA,
    IssueSidecarSpawnIntentRequest,
    SidecarSpawnIntentCommitUnknown,
    SidecarSpawnIntentDescriptor,
    SidecarSpawnIntentDisposition,
    SidecarSpawnIntentIssuancePort,
    SidecarSpawnIntentIssuanceService,
    SidecarSpawnIntentResult,
    SidecarSpawnUnitDescriptor,
)
from trader.application.sidecar_spawn_provider_outcome import (
    ExecuteSidecarSpawnAttempt,
    SidecarSpawnProviderAttemptCommitUnknown,
    SidecarSpawnProviderCancelled,
    SidecarSpawnProviderDecision,
    SidecarSpawnProviderEvidence,
    SidecarSpawnProviderExecutor,
    SidecarSpawnProviderOutcomeCommitUnknown,
    SidecarSpawnProviderPersistencePort,
    SidecarSpawnProviderPort,
    SidecarSpawnProviderTimeout,
)
from trader.application.sidecar_spawn_provider_reconciliation import (
    ReconcileSidecarSpawnOutcome,
    SidecarSpawnProviderReconciliationCancelled,
    SidecarSpawnProviderReconciliationCommitUnknown,
    SidecarSpawnProviderReconciliationDecision,
    SidecarSpawnProviderReconciliationDisposition,
    SidecarSpawnProviderReconciliationEvidence,
    SidecarSpawnProviderReconciliationPersistencePort,
    SidecarSpawnProviderReconciliationPort,
    SidecarSpawnProviderReconciliationResult,
    SidecarSpawnProviderReconciliationService,
    SidecarSpawnProviderReconciliationTimeout,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION,
    SidecarSpawnTerminalInventory,
    SidecarSpawnTerminalInventoryClassification,
    SidecarSpawnTerminalInventoryReadSource,
    SidecarSpawnTerminalInventoryRejection,
    SidecarSpawnTerminalInventoryVerifier,
    VerifySidecarSpawnTerminalInventoryRequest,
)
from trader.application.sidecar_unified_structural_proof import (
    SidecarUnifiedStructuralProofPort,
    SidecarUnifiedStructuralSourceProof,
    prove_sidecar_unified_structural_view,
)
from trader.persistence.sidecar_spawn_attempt_request import (
    SIDECAR_SPAWN_ATTEMPT_ID_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_ID_SCHEMA,
    SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION,
    SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA,
    SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE,
    SidecarSpawnAttemptRequest,
    SidecarSpawnAttemptRequestRecord,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_OUTCOME_STATES,
    SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA,
    SidecarSpawnProviderAttemptGrant,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderBinding,
    SidecarSpawnProviderOutcomeRecord,
    SidecarSpawnProviderRequest,
    SidecarSpawnUnknownReason,
    build_sidecar_spawn_provider_binding,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA,
    SidecarSpawnProviderReconciliationBinding,
    SidecarSpawnProviderReconciliationLookupContract,
    SidecarSpawnProviderReconciliationObservationRecord,
    SidecarSpawnProviderReconciliationUnknownReason,
    build_sidecar_spawn_provider_reconciliation_binding,
)

__all__ = [
    "PRODUCT_CONTROL_DEFAULT_PAGE_SIZE",
    "PRODUCT_CONTROL_MAX_PAGE_SIZE",
    "PRODUCT_CONTROL_QUERY_SCHEMA",
    "PRODUCT_CONTROL_QUERY_TEXT_MAX_LENGTH",
    "PRODUCT_CONTROL_READ_CONTRACT_VERSION",
    "PRODUCT_CONTROL_SNAPSHOT_ID_MAX_LENGTH",
    "PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA",
    "DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION",
    "DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA",
    "DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION",
    "DAILY_REVIEW_PREPARE_FACT_SET_VERSION",
    "DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION",
    "SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA",
    "SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA",
    "SIDECAR_COLLECT_PROOF_ID_SCHEMA",
    "SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION",
    "SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_INTENT_OPERATION_KEY_PREFIX",
    "SIDECAR_INTENT_OPERATION_KEY_SCHEMA",
    "SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION",
    "SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX",
    "SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_PREPARE_COMPLETION_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION",
    "SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA",
    "SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX",
    "SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA",
    "SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION",
    "SIDECAR_SPAWN_DESCRIPTOR_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_DESCRIPTOR_ID_PREFIX",
    "SIDECAR_SPAWN_DESCRIPTOR_ID_SCHEMA",
    "SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION",
    "SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_SPAWN_INTENT_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_SPAWN_INTENT_OPERATION_KEY_PREFIX",
    "SIDECAR_SPAWN_INTENT_OPERATION_KEY_SCHEMA",
    "SIDECAR_SPAWN_UNIT_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_UNIT_ID_PREFIX",
    "SIDECAR_SPAWN_UNIT_ID_SCHEMA",
    "SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_SPAWN_ATTEMPT_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_SPAWN_ATTEMPT_ID_PREFIX",
    "SIDECAR_SPAWN_ATTEMPT_ID_SCHEMA",
    "SIDECAR_SPAWN_ATTEMPT_REQUESTED_STATE",
    "SIDECAR_SPAWN_ATTEMPT_REQUEST_SCHEMA",
    "SIDECAR_SPAWN_ATTEMPT_RECEIPT_SCHEMA_VERSION",
    "SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION",
    "SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX",
    "SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA",
    "SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION",
    "SIDECAR_SPAWN_PROVIDER_AUTHORIZATION_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_OUTCOME_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_OUTCOME_STATES",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_BINDING_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_OBSERVATION_SCHEMA_VERSION",
    "SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REQUEST_SCHEMA",
    "SIDECAR_SPAWN_PROVIDER_REQUEST_SCHEMA",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS",
    "SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION",
    "SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION",
    "SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA",
    "SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX",
    "SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA",
    "SIDECAR_CHILD_JOB_SPEC_ID_PREFIX",
    "SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA",
    "SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX",
    "SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA",
    "SIDECAR_CHILD_JOB_TYPE",
    "SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA",
    "SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA",
    "SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA",
    "SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION",
    "SIDECAR_CHILD_BINDING_SCHEMA_VERSION",
    "SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA",
    "SIDECAR_CHILD_INPUT_CONTENT_NAMESPACE_VERSION",
    "SIDECAR_CHILD_INPUT_REF_PREFIX",
    "SIDECAR_CHILD_INPUT_REF_SCHEMA",
    "SIDECAR_CHILD_INPUT_STORE_SUBTREE",
    "SIDECAR_CHILD_INPUT_STORE_ROOT_IDENTITY_KIND",
    "SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME",
    "SIDECAR_CHILD_INPUT_STORE_ROOT_SCHEMA",
    "AcceptedAgentActivityRead",
    "AgentPublicationRead",
    "AssembleSidecarPrepareManifestRequest",
    "CandidateExplanationRead",
    "CandidateOrigin",
    "CandidateRead",
    "CandidateTimeline",
    "CandidateTimelineEventRead",
    "CompleteSidecarCollectRequest",
    "CompleteSidecarPrepareRequest",
    "CompleteSidecarSpawnRequest",
    "DailyReviewPrepareFactSet",
    "ExecuteSidecarSpawnAttempt",
    "ExplainCandidateRequest",
    "ExplainCandidateResponse",
    "GetAgentActivityRequest",
    "GetAgentActivityResponse",
    "GetCandidateRequest",
    "GetCandidateResponse",
    "GetJobRequest",
    "GetJobResponse",
    "IssueSidecarNextIntentRequest",
    "IssueSidecarSpawnIntentRequest",
    "ReconcileSidecarSpawnOutcome",
    "JobRead",
    "ListAgentActivityRequest",
    "ListAgentActivityResponse",
    "ListCandidatesRequest",
    "ListCandidatesResponse",
    "ListJobsRequest",
    "ListJobsResponse",
    "PrepareBlindPacketArtifact",
    "PrepareBlindPacketFact",
    "PrepareCandidateDisposition",
    "PrepareCandidateFact",
    "PrepareCapturedSource",
    "PrepareDecisionSourceArtifact",
    "PrepareFactProductionResult",
    "PrepareSourceFact",
    "PrepareSourceInventoryEntry",
    "ProduceDailyReviewPrepareFactsRequest",
    "RequestSidecarSpawnAttempt",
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
    "SidecarCollectCommitUnknown",
    "SidecarCollectCompletionDisposition",
    "SidecarCollectCompletionPort",
    "SidecarCollectCompletionResult",
    "SidecarCollectCompletionService",
    "SidecarCollectPublicationFact",
    "SidecarCollectPublicationVerifier",
    "SidecarCollectReceiptFact",
    "SidecarIntentIssuanceDisposition",
    "SidecarIntentIssuancePort",
    "SidecarIntentIssuanceResult",
    "SidecarNextIntentIssuanceService",
    "SidecarPhaseEffectProof",
    "SidecarPhaseEffectProofRejection",
    "SidecarPhaseEffectProofSource",
    "SidecarPhaseEffectVerifierIdentity",
    "SidecarPrepareAssemblyRejection",
    "SidecarPrepareAssemblyResult",
    "SidecarPrepareCommitUnknown",
    "SidecarPrepareCompletionCommitUnknown",
    "SidecarPrepareCompletionDisposition",
    "SidecarPrepareCompletionPort",
    "SidecarPrepareCompletionResult",
    "SidecarPrepareCompletionService",
    "SidecarPrepareEffectEvidence",
    "SidecarPrepareEffectProof",
    "SidecarPrepareEffectProofRejection",
    "SidecarPrepareEffectProofSource",
    "SidecarPrepareEffectVerifier",
    "SidecarPrepareEffectVerifierIdentity",
    "SidecarPrepareFactProductionRejection",
    "SidecarPreparePersistencePort",
    "SidecarPreparePersistenceService",
    "SidecarPrepareSourceEffectFact",
    "SidecarPrepareSpawnAuditClassification",
    "SidecarPrepareSpawnAuditObservation",
    "SidecarPrepareSpawnAuditPort",
    "SidecarSpawnAttemptCommitUnknown",
    "SidecarSpawnAttemptPersistencePort",
    "SidecarSpawnAttemptRequest",
    "SidecarSpawnAttemptRequestRecord",
    "SidecarSpawnAttemptRequestService",
    "SidecarSpawnCompletionCommitUnknown",
    "SidecarSpawnCompletionDisposition",
    "SidecarSpawnCompletionPort",
    "SidecarSpawnCompletionRejection",
    "SidecarSpawnCompletionResult",
    "SidecarSpawnCompletionService",
    "SidecarSpawnEffectDisposition",
    "SidecarSpawnEffectProof",
    "SidecarSpawnEffectProofRejection",
    "SidecarSpawnEffectProofReadSource",
    "SidecarSpawnEffectProofSource",
    "SidecarSpawnEffectVerifier",
    "SidecarSpawnEffectVerifierIdentity",
    "SidecarSpawnIntentCommitUnknown",
    "SidecarSpawnIntentDescriptor",
    "SidecarSpawnIntentDisposition",
    "SidecarSpawnIntentIssuancePort",
    "SidecarSpawnIntentIssuanceService",
    "SidecarSpawnIntentResult",
    "SidecarSpawnProviderAttemptCommitUnknown",
    "SidecarSpawnProviderAttemptGrant",
    "SidecarSpawnProviderAttemptRecord",
    "SidecarSpawnProviderBinding",
    "SidecarSpawnProviderCancelled",
    "SidecarSpawnProviderDecision",
    "SidecarSpawnProviderEvidence",
    "SidecarSpawnProviderExecutor",
    "SidecarSpawnProviderOutcomeCommitUnknown",
    "SidecarSpawnProviderOutcomeRecord",
    "SidecarSpawnProviderPersistencePort",
    "SidecarSpawnProviderPort",
    "SidecarSpawnProviderReconciliationBinding",
    "SidecarSpawnProviderReconciliationCancelled",
    "SidecarSpawnProviderReconciliationCommitUnknown",
    "SidecarSpawnProviderReconciliationDecision",
    "SidecarSpawnProviderReconciliationDisposition",
    "SidecarSpawnProviderReconciliationEvidence",
    "SidecarSpawnProviderReconciliationLookupContract",
    "SidecarSpawnProviderReconciliationObservationRecord",
    "SidecarSpawnProviderReconciliationPersistencePort",
    "SidecarSpawnProviderReconciliationPort",
    "SidecarSpawnProviderReconciliationResult",
    "SidecarSpawnProviderReconciliationService",
    "SidecarSpawnProviderReconciliationTimeout",
    "SidecarSpawnProviderReconciliationUnknownReason",
    "SidecarSpawnProviderRequest",
    "SidecarSpawnProviderTimeout",
    "SidecarSpawnTerminalInventory",
    "SidecarSpawnTerminalInventoryClassification",
    "SidecarSpawnTerminalInventoryReadSource",
    "SidecarSpawnTerminalInventoryRejection",
    "SidecarSpawnTerminalInventoryVerifier",
    "SidecarSpawnUnknownReason",
    "SidecarSpawnUnitDescriptor",
    "SidecarChildJobSpec",
    "SidecarChildJobSpecRejection",
    "SidecarChildBindingCanonicalPayload",
    "SidecarChildBindingEvidenceRejection",
    "SidecarChildBindingEvidenceStructure",
    "SidecarChildBindingRowStructure",
    "SidecarChildInputContent",
    "SidecarChildInputContentRejection",
    "SidecarChildInputContentRootIdentity",
    "SidecarChildBindingStructuralReadPort",
    "SidecarChildChainObservation",
    "SidecarChildChainProofPort",
    "SidecarChildChainSourceProof",
    "SidecarParentSequence4ProofPort",
    "SidecarParentSequence4SourceMode",
    "SidecarParentSequence4SourceProof",
    "SidecarUnifiedStructuralProofPort",
    "SidecarUnifiedStructuralSourceProof",
    "VerifySidecarCollectEffectRequest",
    "VerifySidecarPrepareEffectRequest",
    "VerifySidecarSpawnEffectRequest",
    "VerifySidecarSpawnTerminalInventoryRequest",
    "assemble_sidecar_prepare_manifest",
    "build_sidecar_spawn_provider_binding",
    "build_sidecar_spawn_provider_reconciliation_binding",
    "produce_daily_review_prepare_facts",
    "project_sidecar_child_job_specs",
    "encode_sidecar_child_binding_envelope",
    "encode_sidecar_child_binding_source_payload",
    "encode_sidecar_child_input_payload",
    "encode_sidecar_child_job_snapshot",
    "derive_sidecar_child_input_content",
    "resolve_sidecar_child_input_content",
    "initialize_sidecar_child_input_content_root",
    "verify_sidecar_child_input_content_root",
    "validate_sidecar_child_binding_evidence_rows",
    "read_sidecar_child_binding_structural_evidence",
    "prove_sidecar_parent_sequence4_source",
    "prove_sidecar_child_job_chains",
    "prove_sidecar_unified_structural_view",
    "audit_sidecar_prepare_spawn_evidence",
    "audit_sidecar_prepare_spawn_evidence_full_batch",
]
