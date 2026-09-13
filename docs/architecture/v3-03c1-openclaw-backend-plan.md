# V3-03C1 OpenClaw backend transport adapter — Codex contract

Baseline: `533d330b1efd352e38b75aa2f6dd532ac9c1109f` (#193).
Branch: `codex/v3-03c1-openclaw-backend`; one PR targeting **v3 only**.
Owner: Codex plans and independently reviews; local Claude Code implements.

## Boundary decision

One authority boundary only: adapt one immutable `AgentTask` into one
versioned, bounded OpenClaw cognitive invocation and decode its untrusted
transport receipt into one structurally valid `AgentResult`.

Behavior change: **yes**, a new isolated concrete `OpenClawBackend` and typed
southbound transport contract. Production behavior change: **no**. No V2
module imports or calls it and V3 has no production composition root before
V3-10.

This slice deliberately does **not** implement a real OpenClaw CLI, subprocess,
network client, session store, filesystem artifact source/sink, durable staging,
promotion, persistence, replay/idempotency store, retry/backoff, scheduler,
Prefect, job/candidate transition, CLI/API/UI, prompt/cron/config wiring, or any
trading authority. The injected transport is the only future component allowed
to cross into OpenClaw/session/tool/staging I/O. This PR defines that port and
tests it with hermetic fakes only.

The backend may return opaque references to transport-staged output and
execution/fallback evidence. A reference is evidence, not path authority. The
backend never reads, writes, moves, deletes, recovers, or promotes artifact
bytes. The existing `AgentGateway` independently reads and hashes the referenced
bytes, authenticates execution evidence, validates the complete output, and is
the only component in this vertical test that may create an in-memory
`ValidatedBundle`. Even that bundle grants no durable promotion authority.

## Allowed implementation surface

- `trader/agents/backends/__init__.py`
- `trader/agents/backends/openclaw.py`
- additive exports/documentation in `trader/agents/__init__.py`
- focused `tests/test_v3_openclaw_backend.py` and narrow updates to the existing
  Agent package isolation/export tests
- this plan plus additive V3 architecture/contract documentation

Standard library plus `trader.agents` only. No import from V2 production
modules, `trader.delegation`, `trader.k3_dispatch`, OpenClaw SDK/CLI packages,
Pydantic, persistence, jobs, domain, runtime, configuration, research, strategy,
risk, approval, execution, or dashboard modules.

## Public API and exact typed port

`OpenClawBackend(transport, clock).run(task) -> AgentResult` implements the
existing `AgentBackend` Protocol. Both dependencies are explicit and injected;
there is no discovery or default implementation.

```python
class OpenClawTransport(Protocol):
    def run(self, request: OpenClawTransportRequest) -> bytes: ...

class OpenClawBackendClock(Protocol):
    def now(self) -> datetime: ...
```

The backend calls `transport.run(request)` exactly once with that exact
signature on every dispatch path. It has no alternate/default/recovery method,
no signature probing, no `**kwargs` compatibility fallback, and no duck-typed
"similar" call. This explicitly consumes #181 L-009: normal, failure, default
port-injection rejection, and malformed-return paths are executable contract
tests, so fallback success cannot hide a broken primary signature.

`OpenClawTransportRequest` is a strict frozen/slotted record containing only:

- exact transport contract version `1`;
- fixed agent profile id `polymarket-specialist`;
- deterministic dispatch-scoped session key;
- the exact submitted `AgentTask` snapshot;
- canonical cognitive envelope bytes.

Construction accepts only exact declared types and verifies that the envelope
bytes are the deterministic rendering of the task and that the session key is
the deterministic key for the task. It is a request value, not permission to
write an authoritative path.

`OpenClawTransportError` is the only typed operational exception the port may
use. Only the exact exception class still carrying an exact closed
`OpenClawTransportErrorCode` member receives typed classification; subclasses
and mutated or missing codes are arbitrary transport failures and map to
`FAILED + INTERNAL` without invoking exception-controlled hashing, equality,
or rendering. The closed code vocabulary is:
`provider | auth | quota | timeout | cancelled`. It has no free-text payload,
provider body, credential, prompt, transcript, or chained exception. The backend
maps it to the corresponding 03A result status/error. Any other `Exception`
maps to `FAILED + INTERNAL`; `BaseException` propagates. Transport exception
text is never inspected, copied, logged, or returned.

The transport implementation is responsible for enforcing its own wire/session
timeout against the request deadline. This synchronous backend cannot preempt a
hung injected dependency. The existing gateway still applies its independent
observed deadline checks around `backend.run`.

## Deterministic request rendering

The canonical envelope is UTF-8 JSON with sorted keys, compact separators,
`ensure_ascii=True`, no NaN, and a trailing newline. Its exact top-level schema
is `v3.agent.openclaw-request.v1` and includes:

- envelope/agent contract versions;
- task identity and full immutable input ref/hash tuple in order;
- primary and explicitly allowed fallback provider/model identities;
- created/cutoff/deadline as canonical UTC strings;
- the exact typed tool capabilities in order;
- output schema name/version/hash;
- expected invocation id, prompt ref/hash, and code revision;
- fixed authority declarations: staging references only, no authoritative
  artifact write, no scheduler/domain/retry/trading authority.

The envelope contains no input artifact bytes, path, URL, secret, credential,
free-form prompt, transcript, parent session, arbitrary tool name, shell command,
or authoritative destination. It is bounded by explicit constants for maximum
input refs, fallbacks, tools, and rendered byte length. A valid 03A task outside
this concrete backend's transport limits fails closed before the transport call
with fixed safe `ValueError` text; values are never rendered.

The session key is derived, not supplied by a model or transport. It is a fixed
prefix plus SHA-256 over a domain-separated canonical tuple containing the full
task identity and caller-allocated `expected_provenance.invocation_id`. Thus a
new physical invocation id produces a new session key (#112), while the bounded
key never contains attacker-controlled task text. The response must echo this
exact key; no case-fold, suffix matching, inferred recovery, or cross-session
lookup exists in the backend.

Rendering is public and deterministic for testing/audit, but it grants no I/O
capability. Re-rendering an equal reconstructed task produces byte-identical
output; changing any task field changes the envelope.

## Strict transport response codec

The transport returns exact `bytes`, bounded before UTF-8/JSON decoding. The
backend rejects malformed UTF-8/JSON, duplicate object keys, unknown/missing
keys at every level, noncanonical timestamps, raw/coerced enums, booleans as
integers, non-lowercase digests, duplicate refs/errors, and wrong container or
scalar types. No rejected value or decoder exception text reaches the result.

The exact response schema is `v3.agent.openclaw-response.v1` and carries:

- task id, invocation id, and the exact derived session key;
- status (`completed | failed | timed_out | cancelled`);
- canonical UTC started/finished times;
- requested and optional effective provider/model identity;
- explicit fallback object (`none | native_provider`) with its typed reason and
  optional proof `ArtifactRef`;
- optional execution-evidence `ArtifactRef`;
- ordered, unique `staging_outputs` `ArtifactRef` values;
- optional exact nonnegative token usage;
- declared validation state and unique closed 03A error codes.

`semantic_retry` is intentionally not a transport response value in C1. This
backend invokes one physical cognitive attempt and never decides or performs a
business retry. Native provider fallback may occur inside that one OpenClaw
invocation only when explicitly evidenced. A later deterministic owner may
request a separate semantic-retry invocation in a future contract; C1 does not.

The decoder requires the response's task/invocation/session/requested identity
to match the request exactly. `none` requires effective == primary and no
reason/proof; `native_provider` requires an allowed fallback effective model,
one allowed provider/auth/quota/timeout reason, and a proof ref. Missing,
ambiguous, conflicting, unknown, unsanctioned, or cross-session identity fails
closed. A top-level effective fallback with `none` is never normalized or
invented as fallback (#112). The execution and fallback refs may not reuse one
opaque ref with a conflicting digest; staging output ref ids are unique and may
not conflict with evidence roles.

Completed requires trusted structural provenance, execution evidence, and one
or more staging output refs. The
backend creates `OutputArtifact` values using the **task's pinned schema**, not
a transport-supplied schema. Backend-declared `VALID` remains non-authoritative:
the gateway always performs its existing independent byte/schema/evidence
validation. A completed response declared `INVALID` must carry exactly the 03A
`invalid_output` error, maps to that exact allowed completed-invalid shape, and
can never reach gateway artifact reads; `VALID` and `UNVALIDATED` carry no error.

Failed/timed-out/cancelled shapes must match the 03A closed status/error rules,
carry no outputs, and do not fabricate provenance, effective identity, fallback,
or usage when the transport did not prove them. Auth/quota/provider failures are
machine-readable without response prose. Stale task/invocation/session evidence,
forged model/fallback, missing staging output, and conflicting staging refs
become a safe `FAILED + INTERNAL` result; they are never repaired, promoted, or
retried by this backend.

The backend samples its injected exact-UTC clock immediately before and after
the one transport call. These observations give typed exception and malformed-
receipt paths a real attempt interval. An accepted receipt preserves its own
canonical claimed times only when
`observed_start <= receipt.started_at <= receipt.finished_at <= observed_finish`;
a reversal or claim outside that interval becomes the normal safe
`FAILED + INTERNAL` malformed-receipt result using the observed interval. A
raising, malformed, or backward clock or a start at/after the task deadline
raises fixed safe `ValueError` without dependency text or rendered chaining
(the gateway maps an escaping backend exception to `backend_error`);
`AgentResult` and `AgentGateway` independently enforce their remaining timing
invariants. No wall-clock default is available, and clock `BaseException`
values propagate.

## Existing V2 and incident mapping

| V2/history source | Semantic port into C1 | Deliberately not ported |
|---|---|---|
| `build_t24_envelope`, `empty_context_manifest`, #104 provenance | canonical full task/reference/cutoff/schema/provenance envelope | candidate/research payload construction, context acquisition, path writes |
| `spawn_specialist`, `t24_session_key`, #96/#112 | one typed run call; invocation-bound fresh derived session; exact identity echo | CLI argv/subprocess, stable-task session reuse, session index scraping |
| `_trace_model`, `_trustworthy_identity`, `_normalize_native_fallback_outcome`, `_merge_execution_identity` | strict requested/effective/native-fallback decoding with explicit proof | trace-field guessing, free-text provider classification, route recovery |
| `research_staging_path`, `quarantine_invalid_research`, #99/#108 | opaque staging/evidence refs only; missing/conflicting refs reject | filesystem staging, quarantine, delete/move/recover/promote |
| `DelegationRecord`, JSONL ledgers and reconciliation | immutable task/result evidence only | durable receipt/accounting, crash replay, semantic retry budget |
| OpenClaw prompts/cron | fixed agent id and bounded cognition/authority declaration | production prompt/cron/config changes or registration |

This is a semantic port, never a `master` merge/cherry-pick. #181 L-001 is
partially consumed at the concrete adapter boundary: requested/effective model,
native fallback, session/invocation provenance, typed errors, and backend
replaceability become executable. Daily-review prepare/finalize, promotion,
durable persistence, runtime/Prefect, and production integration remain pending.
L-009 is consumed by the exact one-method transport signature and executable
normal/error/default-injection tests. L-008 is enforced through temp-only
hermetic tests independent of local `data/` or production corpus presence.

## Acceptance and adversarial matrix

1. Byte-identical rendering for equal tasks; every task field mutation changes
   bytes; canonical JSON/UTC; bounds; no secret/path/prompt/transcript/control
   capability; new invocation id gives a different bounded session key.
2. Exact injected port signature and one call only; two interchangeable fake
   transports; missing dependencies fail before calls; no signature probing,
   alternate/default/recovery transport path, retry, or backend branch on task
   type.
3. Primary success and allowed native fallback produce exact valid
   `AgentResult`; requested/effective/provider/model/fallback/proof/session/
   invocation/task fields independently mismatched all fail closed.
4. Typed provider/auth/quota/timeout/cancel exceptions and equivalent strict
   response statuses; arbitrary exception -> internal; BaseException propagates;
   no exception/payload/secret leakage or error-string classification.
5. Invalid/missing/oversized/non-bytes response, malformed UTF-8/JSON, duplicate
   or unknown keys, noncanonical time, wrong scalars/containers/enums/integers,
   duplicate/conflicting artifact refs, missing/empty staging output, stale task
   or session, and unsupported semantic-retry response all fail closed.
6. Completed UNVALIDATED and VALID take the same gateway path; completed INVALID
   rejects before artifact reads. Backend cannot bypass gateway validation or
   create a bundle itself.
7. Hermetic vertical integration:
   `AgentTask -> OpenClawBackend -> AgentGateway -> accepted/rejected`, using fake
   transport, fake artifact/schema/evidence/validator/clock and `tmp_path` only.
   Accepted output bytes are the fake transport-staged bytes independently read
   and hashed by the gateway; forged model/fallback/session, stale/conflicting
   staging, auth/quota/timeout/invalid output yield closed rejection and no
   bundle. No real OpenClaw, network, credentials, production data, or live DB.
8. Structural AST/import tests prove isolated dependencies and no V2 production
   consumer. Focused tests, all V3+packaging, Windows-compatible
   characterization, Agent fixture smoke, changed-file Ruff and diff checks run
   locally; exact PR-head focused-tests, v3-characterization, and Linux
   full-suite CI must all pass before merge. Fixture smoke is harness evidence
   only, never production trajectory proof.

## Compatibility, migration, observation and rollback

03A contract/envelope version 1 and 03B gateway API/reasons are unchanged. The
OpenClaw transport wire contract is new and isolated at version 1; no legacy
receipt is implicitly accepted and no production transport is registered. No DB,
stored artifact, CLI, prompt, cron, config, research schema/input/features,
model policy, research regime, strategy, risk, sizing, approval, execution, or
live migration. Production authority remains V2 until V3-10.

No production observation is required because no real transport or production
consumer exists. Rollback is revert of this PR; no data, schedule, prompt, or
runtime rollback. Durable promotion/persistence/replay, a real OpenClaw
transport/composition root, runtime/Prefect, daily-review vertical wiring, and
PydanticAI remain separate reviewed phases.
