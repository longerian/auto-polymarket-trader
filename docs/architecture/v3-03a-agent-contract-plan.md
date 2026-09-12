# V3-03A Agent contracts — Codex implementation contract

Baseline: `c40b6f4da9a9288868c23af2dd2c7cbc521261ba` (V3-02C3c, #174).
Branch/PR: `codex/v3-03a-agent-contracts`, target **v3 only**.
Owner: Codex designs/reviews; local Claude Code implements; no self-approval.

## Authority and scope

One boundary only: immutable, versioned, in-memory cognitive request/result
evidence with strict structural validation. Behavior change: yes, a new isolated
Python contract API. **Production behavior change: no.** No V2 imports/wiring.

Only `trader/agents/{__init__,contracts,backend}.py`, focused
`tests/test_v3_agent_contracts.py` (additional focused test file if needed), and
architecture documentation may change. Standard library only. No gateway,
backend implementation, serialization/transport codec, subprocess, session,
network, tool invocation, file IO, staging/promotion, persistence, scheduler,
runtime/Prefect, CLI/API/UI, config, prompts, cron, database or production wiring.
No strategy/research/risk/approval/execution changes; no PydanticAI path.

## Exact data contract (version 1)

Use frozen, slots dataclasses, exact nested value types and actual enum members,
immutable tuples only (reject lists/dicts/iterators, do not coerce). Public
constructors validate all fields; frozen instances remain hashable and ordinary
assignment/deletion/nested mutation is impossible. Python reflective bypasses
such as object.__setattr__ are not a security sandbox. Every scalar, container,
nested contract, and enum field accepts only its exact declared type — exact
str/int/tuple, the exact datetime class with an immutable datetime.timezone
instance at exact zero offset (datetime subclasses and custom or mutable
tzinfo are rejected, never normalized or copied), the exact contract class,
the exact enum member — so ordinary subclasses cannot smuggle mutability into
a frozen parent. Exact-type checks never call attacker-controlled
repr/str/format or utcoffset. All rejection sites route through one central
fixed-message helper raising secret-safe ValueError text from None (suppressed
chaining), never rejected values or chained payload exceptions, so a rejection
raised inside an active payload-bearing exception handler renders clean.
No free-text error, exception, log, prompt, transcript or credential field.

- SchemaIdentity: name (bounded nonblank canonical identifier), version (positive
  exact int), sha256 (exact lowercase 64 hex characters). Task/result envelope
  contract_version is exact int 1; reject bool/unknown versions. Schema versions
  are independent positive ints; identity equality includes all three fields.
- ArtifactRef: opaque bounded canonical ref identifier plus lowercase SHA-256.
  Not a path/URL permission; never resolve/read/write it. Input/output refs use
  this same immutable shape. Schema digest/content digest are declarations here;
  verifying actual external bytes and schema contents belongs to later adapters.
- ModelIdentity: separate nonblank bounded canonical provider/model identifiers.
- ModelRequest: required primary ModelIdentity, optional capability identifier,
  tuple of explicitly allowed fallback ModelIdentity values, no duplicates and
  no primary repeated. A capability does not resolve or relax the pinned model.
- ToolPolicy: tuple of unique ToolCapability enums (read_input, web_search,
  web_fetch); empty allowed. No arbitrary tool names, shell, write, control,
  spawn, scheduler or trading capability. Returning a value grants no IO rights.
- TaskIdentity: task_id, opaque task_type, subject_id (canonical bounded ids).
- ExpectedProvenance: invocation_id (caller allocated per physical invocation),
  prompt ArtifactRef, code_revision (lowercase 40 hex Git identity). No default
  session identity or runtime allocation; no uniqueness lookup.
- AgentTask: contract_version, identity, model_request, nonempty unique input
  refs (duplicate ref identity rejected even with a different digest), created_at,
  decision_cutoff, deadline, tool_policy, output_schema, expected_provenance.
  UTC-aware exact datetimes (zero UTC offset, reject naive/nonzero-offset);
  created_at < deadline and decision_cutoff <= deadline. Cutoff may precede
  creation for retrospective tasks; it labels the caller's evidence boundary,
  does not independently inspect evidence or change any research regime.
- FallbackLayer: none/native_provider/semantic_retry; FallbackReason:
  rate_limit/quota/billing/timeout/provider/auth/invalid_artifact. FallbackEvidence:
  layer, optional reason and optional proof ArtifactRef; none requires both absent,
  non-none requires both present; semantic_retry requires invalid_artifact and
  native_provider forbids invalid_artifact. Describes evidence, chooses no retry.
- ResultProvenance: expected ExpectedProvenance echo, requested ModelIdentity,
  effective ModelIdentity, execution evidence ArtifactRef. Backend/session truth
  must later be verified outside model self-report; this object proves only
  structural consistency, not authenticity.
- OutputArtifact: schema SchemaIdentity plus artifact ArtifactRef. Reference-only
  typed output deliberately avoids arbitrary mutable payloads/research schemas.
- Usage: nonnegative exact int input_tokens/output_tokens; total derived if
  exposed, never independently inconsistent. None at result means unobserved,
  not zero. Latency is exact nonnegative timedelta, equals finished_at-started_at.
- ResultStatus: completed/failed/timed_out/cancelled. These describe one attempt,
  never candidate/job terminality. ValidationState: unvalidated/valid/invalid.
- SafeErrorCode: provider/auth/quota/timeout/cancelled/invalid_output/internal.
  Result errors are a tuple of unique actual codes, no arbitrary text.
- AgentResult: contract_version, full immutable task snapshot, status,
  optional provenance, exactly one explicit FallbackEvidence (a required field:
  every result declares NONE/native_provider/semantic_retry; omitted or None is
  rejected, closing the #112 omission ambiguity), tuple of unique
  OutputArtifact refs,
  optional usage, started_at, finished_at, latency, validation_state, errors.
  task_id is a read-only projection from task.identity, never a second truth.
  created_at <= started_at < task.deadline, finished_at >= started_at.
  completed additionally finishes strictly before deadline, requires provenance
  and output. All output schemas exactly equal task.output_schema. Every present
  provenance exactly echoes task.expected_provenance and primary requested model.
  No-fallback effective model equals primary. Non-none fallback requires
  provenance and an explicitly allowed effective model. Missing provenance never
  permits fallback, completed, or valid. Unknown identity on failure stays None;
  do not fabricate it from the request. Usage with unknown provenance is rejected.
  Completed+unvalidated has no errors; completed+valid has no errors;
  completed+invalid requires exactly invalid_output. Non-completed results require
  unvalidated, no output, and at least one error; failed admits provider/auth/
  quota/internal codes only; timed_out requires exactly timeout and cancelled
  exactly cancelled. Earlier operational timeouts are representable; no deadline
  clock, cancellation action, retry or terminal decision is inferred.
  Validation state is declared evidence ONLY, never an authorization/capability
  to promote or mutate; later kernel must independently validate real output.
- AgentBackend Protocol: `run(self, task: AgentTask) -> AgentResult` only.
  No concrete backend/default execution and no submit/poll/cancel/retry methods.
  Test-only fakes demonstrate replaceability; Protocol is not a sandbox and
  untrusted backend returns require later owner validation against submitted task.

## Current code / history mapping

- k3_dispatch.build_t24_envelope and specialist-delegation.md: task/subject,
  requested model, cutoff/deadline/tools/schema -> task values; unchanged V2.
- research_envelope_provenance, _persist_pre_spawn_provenance and
  t24_session_key (#104/#112): prompt/code/invocation evidence -> expected echo;
  no session creation, envelope rendering or persistence extracted in this PR.
- _trace_model, _trustworthy_identity, _normalize_native_fallback_outcome,
  _merge_execution_identity (#96/#112): separate requested/effective, explicit
  fallback proof and no invented identity -> result consistency only.
- #99: output references convey no authoritative destination/write permission.
- #108: schema name/version/hash equality is normative; no prose schema.
- #112: task plus invocation/prompt/code echo rejects cross-invocation evidence;
  no claim that syntactic hashes prove session authenticity or bytes.
- k3_dispatch validation/promotion/reconcile, delegation ledger, scan-12h and
  t2-dispatch control flow stay V2; later V3-03B/03C need separate contracts.

## Acceptance / adversarial matrix

1. Minimal and fully populated task/result, primary and allowed native/semantic
   fallback, fake backend substitution, all statuses, unknown failed identity.
2. Freeze/hashability/alias resistance at every tuple/nested value; exact types,
   raw enum strings, bool/int, unknown envelope version, malformed schema/hash,
   whitespace/empty/control identifiers, duplicate/conflicting refs/tools/models;
   comprehensive regressions for nested/scalar/container/datetime subclasses,
   cross-enum members, custom mutable tzinfo, and timezone subclassing.
3. UTC and ordering: naive/nonzero timezone, creation/deadline equality, cutoff
   equality, start deadline equality, completed deadline equality and microsecond
   neighbors; reversed timestamps and inconsistent latency; negative usage.
4. Every identity/provenance/requested/effective/fallback field independently
   mismatched; unsanctioned model; missing fallback reason/proof; forbidden layer
   reason; changed prompt hash/code/invocation; wrong output schema component.
5. Exhaustive status/validation/output/error/provenance shape combinations;
   no late/missing/invalid result can claim structural completed-valid evidence.
6. Secret sentinel rejection rendering (str/repr/traceback) never leaks values,
   including rejections raised inside an active sentinel-bearing exception
   handler (str/repr/formatted traceback omit the sentinel, __cause__ is None,
   __suppress_context__ is true, and no false __context__-is-None requirement);
   validation never calls attacker-controlled repr/str/format/eq/hash/utcoffset.
   Structural AST/import tests establish stdlib/own-package isolation and no V2
   production consumer/import; fake tests do no subprocess/network/tool/file work.
7. Focused tests, all V3 + packaging, Windows-compatible characterization,
   Agent fixture smoke, changed-file Ruff and diff checks; Linux full-suite,
   focused-tests and v3-characterization CI must all pass on final PR head.

## Compatibility, migration, observation and rollback

No production behavior, schema, wire format or stored evidence changes. No V2
conversion/backfill or implicit legacy acceptance; version 1 is new isolated API.
No live observation needed because nothing consumes it in production. Fixture
smoke is harness evidence only. Roll back by reverting this PR; no data rollback.
Codex independently reviews exact-head diff/tests, requests Claude revisions,
records explicit PASS, then merges only with all required green CI. Final #143
handoff records merge/test evidence and leaves backend/gateway scope pending.
