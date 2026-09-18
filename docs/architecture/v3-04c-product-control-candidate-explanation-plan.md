# V3-04C Product Control candidate explanation (read-only)

Status: Codex-owned implementation contract; published before any 04C
implementation begins

Date: 2026-09-18

Baseline: `299bb281d337de3007734b466a1512398eda3f2d` (PR #252, the
reviewed V3-04B head)

Branch: `codex/v3-04c-product-control-candidate-explanation`; one PR
targeting **v3 only**

Umbrella: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

## 1. Boundary and immutable contract

V3-04A published the transport-neutral Product Control read contract
and V3-04B supplied its one atomic store adapter; neither exposes a
candidate's *why*: 04A reads carry only current projections and 04B's
strict lineage proof is consumed and discarded inside the capture.
This PR owns exactly one additive read-only authority boundary:
`ProductControlReadFacade.explain_candidate`, one new deterministic
query over the unchanged injected `ProductControlReadPort`. Its truth
is the same authoritative `Candidate` snapshot the list/get reads
serve, together with that candidate's complete, strictly validated,
ordered event history — now carried on the 04B-captured
`ProductControlSnapshot` as typed timeline evidence instead of being
re-proved, re-queried, or reconstructed by the facade.

Behavior change: **yes** — additive isolated V3 candidate-explanation
query/read models and snapshot timeline evidence. Production behavior
change: **no** — no production composition or importer, no V2 change,
no DB/schema change, no transport, no UI/CLI/OpenClaw surface, no
mutation, no policy, risk, approval, or execution authority, and no
runtime or scheduler behavior. There is no schema migration and no
durable snapshot persistence: timelines are in-memory projections of
rows the 04B capture already reads, and the existing V1 list/get
contracts, orderings, cursor guarantees, and semantics remain
byte-for-byte unchanged.

The boundary stays a read-only projection authority. It decides no
overdue, retry, eligibility, or transition policy; it copies no
action table and no transition legality table; it adds no second
validation truth for any authoritative object; and the strict
legal-chain proof — every row decoded, every adjacency and head
proven by shared reconstruction and kernel replay — remains exactly
the V3-04B capture's job, extended only to retain what it already
proved.

## 2. Allowed implementation surface

- `trader/application/product_control_read.py`: the new typed origin,
  timeline, safe-event, request/response, and explanation models, the
  one `ProductControlResource.CANDIDATE_EXPLANATION` member, and
  `ProductControlReadFacade.explain_candidate`;
- `trader/application/product_control_store.py`: the same-transaction
  derivation of typed timelines inside the existing capture (section
  5);
- the additive public exports in `trader/application/__init__.py`;
- focused hermetic tests
  `tests/test_v3_product_control_candidate_explanation.py` (facade
  fakes plus real-store adapter coverage, L-008), with minimal
  extensions of the existing 04A/04B suites and their import guards
  only where the additive snapshot field, resource member, package
  exports, or the adapter's now-populated timelines make an existing
  assertion incomplete;
- this plan document now, plus — with the implementation PR that
  completes the phase — one V3-04C section in `v3-contracts.md` and
  one V3-04C phase row/status in the V3 implementation plan's PR
  sequence, because a completed phase must update the repository
  contract status; this documentation pass edits only this plan.

No repository, domain, or schema change should be necessary, and none
is authorized: the module import prohibitions of 04A/04B are
unchanged (no `CandidateStore`, no `sqlite3`, no repository module in
the read module; no new import roots beyond the existing tested
allowlists — anchoring the origin vocabulary may reuse the
`trader.persistence` constants the read module may already import). If
implementation proves any repository/domain/schema edit necessary,
stop and return to Codex: that is another authority boundary and
requires a recorded contract amendment first.

## 3. Request, pagination, and response contract

`PRODUCT_CONTROL_READ_CONTRACT_VERSION` stays exactly `1`: this is an
additive V1 query, not a V2 of the contract, and every new public
typed model carries the exact contract version 1.

`ProductControlResource` gains exactly one member —
`CANDIDATE_EXPLANATION = "candidate_explanation"` — used only to bind
continuation cursors (and the cursor's query fingerprint payload) of
this query; no list operation exists for it.

`ExplainCandidateRequest` is frozen/slotted and strict:
`(contract_version, candidate_id, page_size=50, snapshot_id=None,
cursor=None)`. `candidate_id` follows the existing bounded query-text
rules (nonblank, printable, at most
`PRODUCT_CONTROL_QUERY_TEXT_MAX_LENGTH`); `page_size` remains the
existing bounded 1..200 integer (bool rejected, default 50);
`snapshot_id` and `cursor` follow their existing optional shapes.
`snapshot_id` and `cursor` are mutually exclusive: request
construction validates each field's exact shape only, and the facade
enforces the exclusion after the version check and before any port
call as the typed `INVALID_CURSOR` failure — so the precedence
unsupported-version before request/binding invalidity is observable,
and no invalid combination ever reaches the port.

Pagination is bounded event pagination over the ordered complete
history, reusing the existing pagination machinery unchanged:

- no pin and no cursor loads current truth and serves offset 0;
- an explicit `snapshot_id` loads exactly that retained snapshot and
  serves offset 0 — never a recapture, never a fallback to current
  truth;
- a cursor loads its exact pinned snapshot and continues at its exact
  offset. Continuations reuse the existing `ProductControlCursor`
  unchanged, with resource `candidate_explanation` and a canonical
  SHA-256 query fingerprint binding exactly `candidate_id` — page
  size is not query identity, consistent with every existing list
  page. A pinned request is never recaptured or rebound: a cursor
  whose snapshot is no longer retained fails
  `SNAPSHOT_UNAVAILABLE`, exactly as every existing continuation
  does.

`ExplainCandidateResponse` is a strict mutually exclusive
success/failure shape reusing the existing list-response discipline:
exact V1 contract version always (including on failure); on success
the exact `snapshot_id`, UTC `captured_at`, exactly one
`CandidateExplanationRead`, and an optional next cursor that binds
the response version, resource, snapshot id, and a genuinely
advancing positive offset; on failure no success fields at all.

The success model, `CandidateExplanationRead`, carries: the exact
current `CandidateRead` (the same self-verifying model the candidate
detail read serves); the typed origin; the exact lineage anchor
`Candidate`; the total complete event count of the timeline; and only
the bounded page of ordered safe event reads. The source event
history is complete and fully validated before any page is sliced:
the cursor offset indexes the ordered complete history, response
output is bounded, but validation never is — there is no partial,
lazy, or page-local proof of any event.

## 4. Typed snapshot, origin, timeline, and safe event models

`ProductControlSnapshot` is extended additively with one trailing
default-empty tuple of typed candidate timelines
(`candidate_timelines: tuple[CandidateTimeline, ...] = ()`). Existing
V1 callers and constructors — including every 04A fake and 04B test —
remain source- and behavior-compatible, and the existing list/get
operations ignore the new field entirely.

The typed origin vocabulary is exactly two members, `native` and
`legacy_import`, anchored to the existing persistence origin
constants (`ORIGIN_NATIVE` / `ORIGIN_LEGACY_IMPORT`) rather than
inventing another storage meaning: the values are the recorded origin
strings the strict projection decoder already admits, and no other
member can exist.

Typed candidate event identity is the pair
`(candidate_id, result_version)` — never a delimiter-joined string,
never the SQLite row id. The complete history order is strictly
ascending `result_version`, and each event carries its exact prior
and result version and prior and result state in exact adjacency
from one exact anchor to the current `Candidate` head:

- the native anchor is the exact discovered snapshot — version 0,
  `DISCOVERED`, `Candidate.discovered` of the same identity at the
  candidate's `created_at`;
- the imported anchor is the exact proven imported `Candidate`
  snapshot the linked legacy exports prove, and may legitimately
  start at a later state and version;
- zero-event timelines are valid: an anchored candidate that has not
  transitioned carries its anchor and an empty event tuple.

`ProductControlSnapshot` may omit timelines only for
backward-compatible 04A fake/legacy callers: the trailing empty
default is constructible, and any explain of a present candidate
without exactly one complete matching timeline fails closed as
`SOURCE_CORRUPT`. Timelines that are present may never be orphaned
(their candidate is absent), duplicated (two timelines for one
candidate), non-adjacent (a broken prior/result chain), or in
disagreement with the exact current candidate (a head that is not the
exact projected `Candidate`). Timeline-internal adjacency from its
anchor is proven in the timeline model; candidate linkage — no
orphans, no duplicates, exact head agreement — is proven at snapshot
construction whenever timelines are present.

The safe event projection is derived only from the already validated
existing `CandidateTransitionEvent` plus its stored semantic
fingerprint and `recorded_at`, and exposes exactly: the typed event
identity (`candidate_id` and `result_version`); the event schema
version; prior and result state and version; `occurred_at` and
`recorded_at`; the input fingerprint; the ordered evidence SHA-256
digests (never the raw refs); the semantic fingerprint; the typed
terminal reason; the strategy id; the approval fingerprint; the
originating job id and attempt; and the occurrence id. It
structurally omits the command idempotency key, the actor, the raw
evidence refs, and the SQLite row id — absent from fields, `repr`,
and `asdict` alike. It adds no prose, summary, inferred reason,
retry/action/eligibility field, or per-event required action.

The current action comes only from the exact current `Candidate`
through the existing `CandidateRead` /
`project_candidate_required_action` self-verification; the action
table and transition policy are never copied or derived here.
Transition meaning is the prior/result typed state and version of the
existing event contract; the strict legal-chain proof remains the
shared 04B reconstruction/kernel replay, which this boundary consumes
and never re-implements.

## 5. V3-04B adapter extension

The store adapter extends only its existing one-transaction
capture/reconstruction. The already decoded projection and origin,
the imported-anchor proof, the complete ordered
`CandidateTransitionEventRecord` set, the stored semantic
fingerprints, and the `recorded_at` timestamps are reused while the
existing strict reconstruction and kernel replay prove every row,
every adjacency, and the head; the safe timeline values — origin,
anchor, and the ordered safe event entries — are derived from that
completed proof in the same transaction, and the resulting timelines
are carried on the `ProductControlSnapshot` construction inside the
same capture. The extension adds no repository or list query, no
second decoder, no second connection, no second transaction, and no
policy logic; a candidate whose proof already fails fails exactly as
it does today, now and always before any page could be sliced from
it.

Snapshot content identity is unchanged: the source digest remains
the content-addressed raw authoritative-row digest and the snapshot
id remains the `pcv1-` envelope of schema, source digest,
`captured_at`, and generation. Histories are deterministic
projections of those same rows and do not alter the identity
algorithm in any way. Unchanged-truth reuse (the exact same cached
snapshot object, clock uncalled, capacity unconsumed),
one-transaction atomicity, cache-only exact pinned replay, FIFO
retention and eviction, restart behavior, and all-row corruption
detection remain exact — the retained snapshots simply now carry the
timeline evidence the same proof already established.

## 6. Failure precedence and secrecy

One fixed precedence governs every `explain_candidate` call:

1. a wrong request exact type remains the existing `TypeError`
   raised before any port use;
2. an unsupported request version, then cursor/snapshot request and
   binding invalidity (both pin fields present, wrong cursor
   resource/version/fingerprint), fail as typed failures before any
   port use;
3. the port is invoked exactly once;
   `SOURCE_UNAVAILABLE`/`SOURCE_CORRUPT`/`SNAPSHOT_UNAVAILABLE` from
   that exact load outrank entity absence;
4. after one valid fully reconstructed snapshot, an absent candidate
   is `NOT_FOUND`;
5. a present candidate with a missing, duplicated, mismatched, or
   incomplete timeline is `SOURCE_CORRUPT`;
6. success is built only after the candidate/head/action/timeline
   linkage is exact.

Corruption never falls back and never degrades to `NOT_FOUND`
(L-012). Failures stay the existing fixed-text typed vocabulary —
no new failure code exists — secret-safe, with no raw exception or
rejected value in any rendering; unexpected ordinary port exceptions
map to the fixed safe `SOURCE_UNAVAILABLE` result and `BaseException`
propagation is unchanged.

## 7. Compatibility and rollback

Additive only. No schema or V2 migration; the isolated ledger stays
at its current generation and this boundary never writes anything. No
04A/04B request, response, read model, ordering, cursor guarantee, or
snapshot identity changes; the existing list/get operations and every
existing constructor call site are source-compatible with the
trailing default. No production composition, wiring, import, or
observation exists. Rollback is code revert plus deletion of the new
models, query, derivation, tests, and exports; no data or schema
state exists to roll back.

## 8. Acceptance matrix

1. Strictness of every new typed model: frozen/slots, exact declared
   types only (bool never an int, tuples never lists, UTC-only
   datetimes, lowercase hex64 digests, duplicate rejection), the
   exact V1 contract version on every public model including every
   failure response, mutually exclusive response shapes, and the
   next-cursor binding (version, resource, snapshot id, positive
   advancing offset).
2. Native and imported timelines with zero and nonzero event counts,
   including every `CandidateState` as a reachable current head and
   every legal transition family/branch of the domain kernel
   (`ALLOWED_TRANSITIONS`) proven in at least one timeline: exact
   prior/result state and version adjacency, anchor exactness
   (native version-0 discovered anchor; imported anchor that may
   start later), head equality with the exact current candidate, and
   valid zero-event timelines.
3. Typed event identity and order: identity is exactly the
   `(candidate_id, result_version)` pair, unique within a timeline,
   strictly ascending, never a delimiter string, with the SQLite row
   id provably absent.
4. Exact current-candidate binding and action parity: the
   explanation's `CandidateRead` equals the `get_candidate` read
   over the same snapshot, and its action equals the authoritative
   projection for every state — no second action table exists.
5. Deterministic response equality for identical requests over the
   same pinned snapshot, and exact pinned replay across pages: after
   the first page, current-truth advancement (writer commits and
   fresh captures) can never change the pinned timeline, its pages,
   or its snapshot id.
6. Bounded page sizes 1..200 (default 50; 0, 201, bool, non-int
   rejected), page boundaries, the final page, and the empty page at
   offset == total count with no next cursor.
7. Cursor and pin discipline: wrong resource, wrong contract
   version, different candidate fingerprint, and `snapshot_id` plus
   `cursor` together fail `INVALID_CURSOR` before any port call; an
   evicted or restart-lost pinned snapshot fails
   `SNAPSHOT_UNAVAILABLE`; a pinned request never recaptures or
   rebinds; the port is invoked exactly once per operation.
8. Concurrent writer commits around a capture never mix candidate
   projection and event truth — each explanation is served from one
   internally consistent pinned snapshot whose timeline was derived
   in the same read transaction.
9. Corruption fails closed before any slicing: malformed or
   noncanonical event payloads, version gaps or adjacency breaks,
   forged semantic fingerprints, illegal or forged events, orphan
   events, imported-origin proof failure, and projection/head drift
   all fail as `SOURCE_CORRUPT` with no partial validation and no
   page output.
10. Error precedence end to end: `TypeError` before port use;
    unsupported version before request/binding invalidity; load
    failures (corrupt, unavailable, snapshot-unavailable) over
    entity absence; absent candidate after one valid snapshot is
    `NOT_FOUND`; a present candidate without exactly one complete
    matching timeline — including a legacy 04A fake snapshot with
    default-empty timelines — is `SOURCE_CORRUPT`, never `NOT_FOUND`
    and never a silent success.
11. Safe exposure and omission: the command idempotency key, actor,
    raw evidence refs, and SQLite row id are absent from every new
    model's fields, `repr`, and `asdict`; secret sentinels planted in
    stored rows never appear in any success value, failure text, or
    rendering; no prose, summary, inferred reason, or per-event
    action field exists.
12. Retention, eviction, and restart: exact pinned replay from the
    retained FIFO; eviction and adapter restart make old ids answer
    `SNAPSHOT_UNAVAILABLE` through the facade; unchanged truth
    returns the exact same snapshot object carrying identical
    timelines with the clock uncalled; the raw-row digest and
    `pcv1-` identity are unchanged by the timeline extension (a
    fixed clock reproduces identical ids).
13. Unchanged 04A/04B behavior: list/get models, requests,
    responses, orderings, cursor guarantees, snapshot identity, and
    adapter capture semantics hold, and the existing focused suites
    pass with only the minimal additive extensions this plan
    authorizes.
14. Production isolation and no-migration guards (AST allowlists
    plus the clean-interpreter probe): no forbidden layers, no
    production importer, no live-database contact, and no
    schema/ledger write anywhere in the boundary.
15. Regressions: changed-file Ruff; the focused 04A, 04B, and 04C
    suites; the V3 boundary/import-guard tests; the V3
    characterization suite; and the full pytest suite (Windows-local
    runs exclude the four known Unix-only fcntl collection
    blockers) on the exact head.

## 9. Out of scope

No system status, runtime health, recent failures outside this
candidate, performance, or daily-report reads; no northbound
transport of any kind; no current dashboard/UI, CLI, or OpenClaw
surface; no commands or mutations; no risk classes, authn/authz,
command idempotency, or audit plane; no Prefect/scheduler/runtime
change; no production OpenClaw composition; no V2 import or wiring;
no production DB, config, prompts, or cron change; no strategy,
research, risk, approval, or live-execution semantics; and no
`master` or production authority. These remain later, separately
contracted 04 slices exactly as #143 sequences them.

## 10. Implementation and review gate

This contract is published and agreed before implementation: V3-04C
code must not begin until this document is the accepted normative
base, and any deviation requires a Codex-recorded contract amendment
first.

Claude Code performs every concrete file/code edit under this
contract; Codex independently reviews the exact-head diff and
validation evidence and returns concrete findings until it records
an explicit PASS. Merge only to `v3`, and only after the required
local validation and all required GitHub checks (`focused-tests`,
`v3-characterization`, `full-suite`) are green. After merge, update
#143 and #181 with the compressed handoff and semantic lessons, and
delete the feature branch.
