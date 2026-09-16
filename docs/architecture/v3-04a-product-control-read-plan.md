# V3-04A Product Control read boundary (transport-neutral)

Status: Codex-owned implementation contract

Date: 2026-09-16

Baseline: `2c14d22526516bdbfd8e709c9733387ac8b43a57` (PR #230)

Branch: `codex/v3-04a-product-control-read`; one PR targeting **v3 only**

Umbrella: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

## 1. Boundary, behavior and non-authority

This PR owns exactly one new authority boundary: the read-only, in-process,
transport-neutral Product Control read contract. One
`trader.application.product_control_read` module defines the public contract
version 1 request/response/read models, the one explicitly injected
`ProductControlReadPort` Protocol that returns a single cross-resource
immutable source snapshot, and the one deterministic
`ProductControlReadFacade` implementing candidate, job, and
accepted-agent-activity list/get reads over that snapshot.

Behavior change: **yes** — one additive isolated application package.
Production behavior change: **no** — no production module imports or composes
it. There is no store adapter in 04A: the existing V3 repositories do not yet
expose one atomic cross-resource list snapshot, so the real V3-store adapter
is a separately reviewable **V3-04B** authority boundary. All 04A tests are
hermetic fakes (L-008).

The boundary grants no authority: it opens no store, repository, SQLite
connection, or filesystem fact; it mutates nothing; it decides no overdue,
lease-active, retry, eligibility, or workflow policy; it computes
`required_action` only through `project_candidate_required_action`; and its
accepted-agent-activity reads are acceptance evidence only, never a fabricated
history of rejected gateway attempts.

## 2. Allowed implementation surface

- new `trader/application/` package: `product_control_read.py` plus a small
  `__init__.py` public surface;
- this plan document, one V3-04A section in `v3-contracts.md`, and one
  V3-04A row in the implementation-plan PR sequence;
- focused hermetic tests `tests/test_v3_product_control_read.py`.

Standard library and the pure V3 contract modules only. The module imports
the exact frozen/slots stdlib dataclasses, the pure `trader.domain`,
`trader.jobs`, and `trader.agents.contracts` values, and the public
read-handoff values exported by `trader.persistence`
(`AgentAcceptanceReceipt`, `AgentPublicationRecord`, `AgentPublicationState`).
It must not import `CandidateStore`, any repository module, `sqlite3`,
dashboard modules, operations, CLI, HTTP, Prefect, or strategy/risk/execution
modules. No serializer or transport encoding is introduced: the continuation
cursor stays a typed value.

## 3. Port and snapshot contract

`ProductControlReadPort.load(snapshot_id)` receives `None` for the current
snapshot or an exact snapshot id for continuation/detail pinning, and returns
one `ProductControlSnapshot`: a bounded nonblank id, a UTC `captured_at`, and
the exact tuples of authoritative `Candidate`, `DomainJob`,
`AgentAcceptanceReceipt`, and `AgentPublicationRecord` values of one point in
time. Snapshot construction is fail-closed: exact tuple/item types, unique
candidate/job/receipt/publication ids, and no orphan or misbound publication —
every publication must bind, by both receipt id and semantic fingerprint, the
exact receipt present in the same snapshot.

A `None` return for an exact requested snapshot id means exactly that: the
requested snapshot is unavailable (typed `SNAPSHOT_UNAVAILABLE`). A `None`
return for a current load is a different outcome: the port failed to provide
present truth and the read fails closed as `SOURCE_UNAVAILABLE` — never as
unavailability of a specific snapshot and never as corruption. The returned
snapshot must carry the exact requested id; a different id or a non-snapshot
value is corruption (`SOURCE_CORRUPT`). The port signals source
unavailability and authoritative corruption with the typed fixed-text
`ProductControlSourceUnavailable`/`ProductControlSourceCorrupt` exceptions.
Corruption is never treated as absence and never falls back (L-012).

## 4. V1 read semantics

- Candidate list order: `(updated_at DESC, candidate_id ASC)`; filters:
  state(s), `workflow_id`, `market_id`. The read model carries the exact
  immutable `Candidate` plus `required_action` obtained only from
  `project_candidate_required_action`; the action table is never duplicated.
- Job list order: `(deadline_at ASC, scheduled_at ASC, job_id ASC)`;
  filters: status(es), `job_type`, `subject_type`, `subject_id`. The read
  model is a safe lossless projection of status, schedule/deadline, attempts,
  input/output evidence, lease owner/expiry, error classification, runtime
  ref, and created/started/completed timestamps. It never derives
  overdue/lease-active/retry/action policy and never exposes
  `JobIdentity.idempotency_key` or `DomainJob.claim_token` in any read model,
  cursor, `repr`, or failure.
- Accepted-agent-activity order: `(recorded_at DESC, receipt_id ASC)`;
  filters: `task_type`, `subject_id`. The read model preserves the exact
  accepted `AgentResult` (provenance, fallback evidence, safe errors, outputs,
  usage) plus the receipt id, semantic fingerprint, gateway check time, and
  recorded time. Publications are validated to bind their activity by both
  receipt id and semantic fingerprint — enforced at snapshot validation and
  again in the read model — while the deterministic join/grouping itself uses
  receipt id, sorting `(prepared_at ASC, publication_id ASC)`; they preserve
  publication
  id/state, receipt/output fingerprints/refs, target path, and
  prepared/committed times, and omit acceptance/publication idempotency keys,
  the nonce, resolved root, device/inode/root identity, marker/snapshot/
  source paths, and internal filesystem capabilities.
- Page size is bounded (default 50, maximum 200). The typed continuation
  cursor binds contract version, resource, exact snapshot id, nonnegative
  next offset, and a SHA-256 canonical query fingerprint; reuse with a
  different resource, version, or filter fails closed as `INVALID_CURSOR`.
  Pagination is deterministic facade-side slicing over the pinned full
  snapshot; a continuation is never silently rebound to newer truth. Get
  requests may pin a snapshot id, otherwise they read current.
- Every public response and read model carries the exact V1 contract
  version — a response is V1 even when it reports an unsupported request
  version. The candidate read model is self-verifying: its `required_action`
  must equal the authoritative projection of its exact candidate. Response
  types are strict mutually exclusive success/failure shapes; list responses
  carry the snapshot id, UTC `captured_at`, items, and next cursor, and a
  present next cursor must bind the response contract version, the
  response's exact resource, the response snapshot id, and a genuinely
  advancing positive offset.
- Every facade operation invokes the port exactly once and projects only the
  returned snapshot.

## 5. Failure taxonomy and strictness

Typed secret-safe codes, fixed public text, never exception text or rejected
values: `UNSUPPORTED_CONTRACT_VERSION`, `INVALID_CURSOR`,
`SNAPSHOT_UNAVAILABLE`, `SOURCE_UNAVAILABLE`, `SOURCE_CORRUPT`,
`NOT_FOUND`. Unexpected ordinary port exceptions map to the fixed safe
`SOURCE_UNAVAILABLE` result; `BaseException` is never caught. Version and
cursor binding are checked before any port call.

Every public value is frozen/slots and accepts only exact declared types:
bool is never an int, naive/non-UTC datetimes are rejected (the
contract-minted `captured_at` requires the exact UTC timezone; projected
authoritative datetimes mirror the authoritative offset-zero rule), tuples
never lists, duplicate filter members and duplicate entity ids are rejected,
the exact V1 version is enforced on every request, cursor, response, and
read model, and mismatched publication/activity, publication/receipt
id-plus-fingerprint, and commit/state linkages plus malformed
fixed digests are rejected with expectation-only messages. This adds no
second validation or policy truth for the underlying authoritative objects.

## 6. Compatibility and rollback

No HTTP, Web UI, current dashboard route/model, CLI, OpenClaw prompt,
mutation, command/risk taxonomy, authorization, audit plane, scheduler,
Prefect, runtime transport, composition root, production DB, V2 import or
wiring, migration/schema, or strategy/research/trading/risk/config behavior
changes; `data/trader.db` is never read or contacted. Rollback is deletion of
the new package, test, and docs; nothing else references them.

## 7. Acceptance matrix

1. Constructor strictness/immutability/UTC/uniqueness/linkage of snapshot,
   requests, cursor, read models, and responses (mutually exclusive shapes):
   the exact V1 version on every public response and read model — including
   every facade-emitted failure — direct-construction version strictness, the
   self-verifying candidate action, publication/receipt id-plus-fingerprint
   linkage, and the list-response next-cursor binding (version, resource,
   snapshot id, positive offset).
2. Deterministic filters/order for all three resources plus publication
   ordering inside one activity.
3. Page boundary, final page, empty page, and bounded page size.
4. Current load then continuation pinned to the same snapshot id while the
   fake current truth advances; exact requested-id return.
5. Cursor resource/version/filter/fingerprint mismatch and missing/changed
   snapshot fail closed; corrupt-present is distinct from absence (L-012),
   with no retry or second port call.
6. Exactly one port invocation per facade operation, including pinned
   continuations and detail reads.
7. Exhaustive `CandidateState` action parity through the authoritative
   projector; only `TRADE_ELIGIBLE` approves.
8. Job field fidelity across every status shape plus explicit
   `claim_token`/`idempotency_key` absence from fields, `repr`, and `asdict`.
9. Accepted `AgentResult` provenance/output/fallback/safe-error fidelity,
   publication join/order/state fidelity, and explicit sensitive/capability
   omission.
10. Typed unsupported/corrupt/unavailable/unexpected/not-found results with
    no secret leakage; `BaseException` propagation.
11. Dependency/import guards (AST allowlist plus a clean-interpreter probe)
    proving no forbidden layers, no production importer, and no live-database
    contact.
12. Focused 04A tests, changed-file Ruff, the V3 characterization suite, and
    the full pytest suite run locally on the exact head.

## 8. Review gate

Claude Code performs every file/code edit under this contract; Codex reviews
the exact-head diff and validation evidence and returns concrete findings
until it records PASS. The PR targets only `v3` and merges only after PASS,
required local validation, and green CI.
