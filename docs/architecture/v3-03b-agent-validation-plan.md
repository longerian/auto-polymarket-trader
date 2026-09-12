# V3-03B Agent Gateway validation kernel — Codex contract

Baseline: `b936980a21b6a91d1e736b17b0c6f064ee7fb635` (#182).
Branch: `codex/v3-03b-agent-validation`; one PR targeting **v3 only**.
Owner: Codex plans and independently reviews; local Claude Code implements.

## Boundary decision

One authority boundary: deterministic acceptance of one cognitive invocation's
untrusted result into an immutable **in-memory validated bundle**. Behavior
change: yes, new isolated application API. Production behavior change: **no**.
No promotion port: durable promotion, filesystem staging, receipt persistence,
atomic writes and replay fencing constitute a second authority and are deferred
to a separately contracted 03B2/03C slice. An accepted bundle is evidence at a
point in time, never permission to write a path, advance a job/candidate, or trade.

Allowed implementation: `trader/agents/gateway.py`, optional own-package ports
and value modules, `trader/agents/__init__.py`, focused gateway tests, and these
architecture docs. Preserve 03A constructors and protocol semantics. Existing
03A isolation tests may be narrowly extended to recognize the new own-package
modules, without removing their no-production-consumer checks.
Standard library and own-package imports only. No concrete backend, subprocess,
session, network, tool, file IO, persistence, V2 imports or production wiring.
No scheduler/runtime/Prefect, CLI/API/UI, prompts/cron/config, strategy, research
regime, risk, approval or execution changes. Production authority stays V2 until
V3-10. 03C owns concrete OpenClaw transport and separately approved integration;
PydanticAI remains later work.

## Exact API and trusted ports

`AgentGateway(backend, artifacts, schemas, evidence, validator, clock).run(task)`
returns a strict frozen `GatewayOutcome`. All dependencies are explicitly
injected, with no defaults, discovery or backend-specific branches. Protocols
are typing contracts, not a sandbox. The composition root must supply trusted,
read-only deterministic ports independently of backend self-report:

- `ArtifactSource.read(ref: ArtifactRef) -> bytes`: resolve only the requested
  opaque reference to immutable bytes. Kernel requires exact bytes and computes
  SHA-256 itself, matching the requested digest. No implicit path/URL handling.
- `SchemaSource.read(schema: SchemaIdentity) -> bytes`: supply the exact pinned
  schema definition; kernel checks exact bytes and SHA-256 against schema hash.
  The source must bind name/version as well as hash to its trusted registry.
- `ExecutionEvidenceVerifier.verify(task, result, execution: bytes,
  fallback: bytes | None) -> bool`: independently authenticate runtime evidence,
  including task/invocation/prompt/code, requested/effective identity, explicit
  fallback layer/reason (including NONE), attempt times and binding of ALL output
  references/digests to this invocation. It must reject missing, ambiguous,
  cross-session or merely model-authored assertions. Kernel supplies only
  digest-verified evidence bytes; hash equality alone is not authentication.
- `OutputValidator.validate(task, schema: bytes,
  outputs: tuple[ArtifactContent, ...]) -> bool`: authoritative deterministic
  validation of the entire output set against the exact schema and task-specific
  subject/input/cutoff constraints. No backend's VALID flag bypasses this port.
  Reject incomplete/invalid payloads, unknown schemas and evidence later than
  task.decision_cutoff. Cutoff is inclusive and is an evidence boundary, not a
  second invocation deadline; retrospective task cutoffs remain supported.
- `GatewayClock.now() -> datetime`: exact UTC datetime as in 03A; trusted clock,
  explicit injection, no wall-clock default. Reads must never move backwards.

Port booleans require `is True`, never truthiness/coercion. Exceptions or wrong
types fail closed; no exception strings, payloads or tracebacks enter outcomes.
Ports do not decide gateway acceptance, retry, scheduling, promotion or domain
terminality. Kernel chooses acceptance only after all checks pass.

## Invocation and failure semantics

1. Reject a non-exact AgentTask with fixed safe ValueError from None before
   dependency calls. 03A immutable exact constructors remain the structural
   boundary; reflective Python mutation is not a sandbox guarantee.
2. Read the clock before backend dispatch. Before task.created_at: reject
   not_started; at/after deadline: deadline_expired, with zero backend calls.
3. Invoke backend.run(task) exactly once. No internal retry, fallback execution,
   cancellation, queue, dedup store or scheduling. Each caller must allocate a
   fresh invocation ID per physical invocation; durable reuse fencing is later.
   TimeoutError becomes backend_timeout; other Exception becomes backend_error.
   BaseException (KeyboardInterrupt/SystemExit) propagates, returning no bundle.
4. Read clock after return (also after ordinary exception). Deadline equality
   and later reject regardless of a timely backend self-report; bad/backward
   clock rejects. A synchronous function cannot preempt a hung dependency:
   transport timeout enforcement remains 03C/runtime responsibility. No claim
   of hard cancellation or timeout-at-deadline is made.
5. Require exact AgentResult and full result.task == submitted task, not only
   task_id. All 03A provenance/model/fallback/schema invariants still apply.
   Require dispatch_time <= result.started_at <= result.finished_at <= observed
   return time. Wrong type -> invalid_result; wrong full snapshot -> task_mismatch;
   impossible observed interval -> invalid_timing. Non-completed results yield
   backend_failed/backend_timeout/backend_cancelled; no output reads/validation.
   Backend-declared INVALID rejects invalid_output. VALID and UNVALIDATED both
   take the identical independent validation route.
6. For completed candidates, snapshot schema bytes and execution/fallback/output
   artifact bytes once per exact ref. Reject conflicting digests for the same
   opaque ref across these artifact roles; never reread an output after validation.
   Reject missing/wrong-type content, hash mismatch or a port exception. Check
   the clock after every external port call; expiry/backward clock prevents any
   further calls and discards any partial output. Authenticate execution evidence,
   then validate the complete tuple of actual output bytes. No partial success.
7. Final clock check before acceptance. Return the same exact immutable output
   bytes that were hashed and passed to validator, with original result, pinned
   schema bytes and checked_at. Do not rewrite backend validation_state or invent
   provenance. Any failure returns no result/payload/bundle, only a closed reason.

Use a closed GatewayReason enum with accepted, not_started, deadline_expired,
clock_error, backend_timeout, backend_error, invalid_result, task_mismatch,
invalid_timing, backend_failed, backend_cancelled, invalid_output,
artifact_error, artifact_hash_mismatch, artifact_ref_conflict, schema_error,
schema_hash_mismatch, evidence_error, evidence_rejected, validation_error.
Precedence follows the sequence above; after-call clock failure/expiry outranks
the call's exception/invalid return. Missing bytes have artifact_error, not a
fabricated schema-invalid diagnosis (#108/#112).

`ArtifactContent` is strict frozen/slotted: ArtifactRef plus exact bytes, digest
checked on construction. `ValidatedBundle` is strict frozen/slotted: AgentResult,
schema bytes, tuple of ArtifactContent in result.outputs order, checked_at. Its
constructor checks completed/non-invalid, exact schema digest, exact full output
ref tuple, and finished_at <= checked_at < deadline; no independently mutable
payload. GatewayOutcome reason accepted iff bundle present, else no bundle.
Public records prove structural consistency, not cryptographic authorization:
direct construction cannot substitute for running trusted validation. No API
consumes a bundle as a promotion capability in this phase.

## Existing code and historical mapping

| Existing source | Boundary retained / isolated analogue |
|---|---|
| k3_dispatch.build_t24_envelope; empty_context_manifest; research_envelope_provenance | exact task/subject/input/cutoff/schema/prompt/code snapshot; no envelope rendering or context acquisition extracted |
| t24_session_key; _persist_pre_spawn_provenance; _merge_execution_identity | caller-allocated invocation identity + full task echo; durable sidecars/ledger deferred |
| _trace_model; _trustworthy_identity; _normalize_native_fallback_outcome | independent evidence verifier for requested/effective model and explicit fallback; no route normalization in kernel |
| delegation.DelegationRecord; append_delegation_record; ledgers.py | immutable outcome is in-memory only; no durable receipt or accounting claim (#96) |
| delegation.research_staging_path; promote_valid_research/v2; k3_dispatch validation/reconcile | snapshot verified bytes and require full independent validation; never recover/move/promote an authoritative path (#99) |
| research.load_research; research_v2.load_research_v2; schema descriptors in models/research_v2 | trusted schema + validator ports; no second research validator or changed schema (#108) |
| #112 same-session fallback/quarantine/envelope incidents | invocation/output binding and explicit proof; invalid bytes cannot yield accepted output, no fake quarantine/persistence evidence |

These are incident-family contract regressions, not production trajectory proof.
The project eval policy was read; fixture smoke is harness evidence only.

## Acceptance matrix and review

- Two interchangeable hermetic backends; primary, allowed native and declared
  semantic fallback; VALID self-report cannot skip validation; no invented retry.
- Every task field independently mismatched, sibling and prior invocation result,
  equal reconstructed task accepted, wrong result/subclass rejected safely.
- Deadline/creation equality and microsecond neighbors; backward/invalid clock;
  false timely self-report, before-dispatch start and future finish; expiry at
  every port boundary, no subsequent calls or accepted partial result.
- Failed/cancelled/timeout/exception backend paths; zero/one exact backend calls;
  no artifact/validator calls on early rejection; safe sentinel exceptions.
- Schema name/version/hash, content hash/ref conflict, wrong/missing artifact,
  execution/fallback proof disagreement, output set/invocation mismatch, false
  or truthy non-bool verifier and validator; errors cannot leak payload text.
- Actual immutable bytes bound to accepted result and validator input; multi-output
  all-or-none, source changed after read cannot substitute output; source caching.
- Fake validator demonstrates valid JSON vs complete schema/task/cutoff rejection;
  cutoff equality accepted and one microsecond after rejected without new research
  policy. Trusted-port responsibility and limitations explicit in docs/tests.
- Strict constructor and alias/subclass/enum/UTC safety for new value records;
  package AST/import isolation and no production consumer; no IO in kernel/fakes.
- Focused tests + all V3/packaging, Windows-compatible characterization, fixture
  smoke, changed-file Ruff and diff checks locally; exact PR-head focused-tests,
  v3-characterization and Linux full-suite CI green before merge.

Codex independently reviews exact-head diff and validation evidence; findings go
back to Claude. Implementer never self-approves. Record explicit Codex PASS before
merge. Update #143 with contract and final handoff; remove feature branch.

## Compatibility / migration / rollback

03A API/envelope v1 unchanged, additive isolated imports only. No stored schema,
wire codec, DB, runtime/prompt, research or policy migration. No production
observation required since there is no production consumer; future concrete ports
need their own provenance/schema/transport proof and integration contract.
Rollback is code revert of this PR; no data rollback or production operation.
