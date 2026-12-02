# V3-06V controlled interruption after durable child START

Status: **CODEX PLAN APPROVED — LOADER-PATH FIX AWAITS REVIEW AND EXACT-HEAD CI**
Date: 2026-12-02
Parent / semantic ledger: #143 / #181
Base: `v3` at `944dc52dfc2954286440ea13d29e7468a486202a`
Sole merge target: `v3`
Plan, safety boundary, acceptance, and independent exact-head review: Codex
Implementation and revisions: Claude Code using the operator-configured GLM model

## Decision

Add one Linux-only, fixture-only scenario that composes the existing 05D
test-owned process-interruption protocol with the existing 06U read-only
post-exit audit, at a point where a genuine isolated V3 DomainJob child
CLAIM and START transaction has returned and committed. A fixed ready signal
must mean the existing write seam returned after durable commit. The writer
then waits before its next write or external operation. The parent validates
the retained process identity/group and all known descendants with the
existing exact-identity ownership evidence, interrupts only that test-owned
process scope once, and proves every member gone before any post-exit store
open. A fresh interpreter reopens the same isolated V3 file only through the
existing 06U `mode=ro` / `query_only` opener and existing read-only audit/read
ports, then classifies the persisted facts as unfinished. It must not infer
success, authorization, or recovery from the interruption or an empty/partial
projection.

This proves only that one synthetic, durably committed child chain can be
independently observed after an explicitly controlled process interruption.
If the interrupted writer is a lightweight isolated writer rather than the
Prefect executor, describe it as durable audit after a real process
interruption; do not claim a Prefect runtime recovery. No automatic recovery
is implemented or claimed.

## Prior coverage and non-duplication

- 05D already proves exact test-owned process/group identification,
  pre-interruption owner validation, bounded waits, and fail-closed cleanup;
  its synthetic read-only Prefect port does not commit DomainJob/subtask
  business facts.
- 05G proves a scheduled Prefect row that was not yet claimed survives a
  natural process exit and is consumed in a later bounded runtime. It does
  not cover an already committed claim/start or interruption of `RUNNING`
  work.
- 06N–06S prove the real synthetic child publication/registration/CLAIM/START
  seams and sibling boundaries in the bounded Prefect fixture lifecycle.
- 06T/06U prove an in-writer read audit and a fresh-interpreter read-only
  audit after natural writer exit. Neither interrupts a writer after a
  committed child transition.

06V adds only that missing intersection: durable synthetic child truth,
explicitly interrupted process, fully reaped ownership scope, and independent
06U-style read-only reconstruction.

## Frozen boundaries

- Change only isolated test fixture code, the necessary tests/guards, and this
  acceptance ADR. No production source, schema, migrations, dependencies,
  Prefect configuration, CI configuration, or timeout changes.
- Use the existing 06N–06U fixture seams and existing 05D exact-identity
  process protocol where they can be reused without weakening them. No
  real Agent, provider, scheduler, deployment, external network, dispatch,
  business service, or trading path.
- Use only the same test-created temporary root/store and fixture-owned
  publication root. Do not open or inspect the main checkout or any live/V2
  database or ambiguous fixture.
- The ready signal is emitted only after the genuine CLAIM/START call returns
  from its durable transaction. Record whether its SQLite transaction is
  closed and whether any connection remains open/checked out. Do not signal
  readiness from before commit, from an exception handler, or from a fabricated
  row/file. The writer must block before its next write or external operation.
- Preserve the existing CLAIM/START, publication, parent, sequence-4, and
  sibling invariants. No replay, retry, automatic reclaim, RUNNING recovery,
  sequence-5/collect, parent closeout, D2 source selection, authority, or
  success/approval projection.
- Reuse the 06U fixed value-free failure/output discipline and strict
  read-only opener. If SQLite has a hot journal, WAL/SHM, unsupported mode, or
  any state rejected by the opener, preserve it and assert fixed rejection
  plus zero writes. Do not repair, checkpoint, remove a sidecar, fall back to
  a writable opener, or weaken guards.
- Never use `killall`, `pkill`, process-name/port sweeps, bare unverified PID
  signaling, or cleanup of any process not created and retained by the test.
  If exact ownership cannot be proven, stop and preserve the isolated root.
- Child/reader transport may contain only fixed stage/classification labels,
  bounded counts, exact minimum synthetic identifiers, and safe process
  ownership facts. No token, evidence content, paths, logs, raw SQLite errors,
  credentials, or real configuration.
- D2 remains undecided. Do not touch protected 06I files or any archived
  06K–06U material.

## Acceptance

1. One Linux-only scenario commits the genuine selected child CLAIM and START
   through existing seams, including its required durable publication chain.
   At the signal boundary it proves the exact sequence-4 head, selected child
   identity, event count/status, and publication presence through only
   synthetic identifiers. It records the transaction/connection boundary.
2. A fixed readiness marker is observed with a finite timeout while the
   process is held before the next write/external operation. Before one
   interruption, the parent revalidates the retained writer PID/group and
   every known process identity through the existing ownership mechanism; the
   group/process inventory contains only test-created members. Every signal
   and wait is bounded and ownership-scoped. No ordinary `finally` behavior
   is relied upon.
3. The test proves the writer and every known child/service process have
   exited before starting any post-exit reader. If the ownership or teardown
   proof fails, it preserves the root and fails closed.
4. A fresh Python interpreter on the same isolated V3 store/root uses the
   existing 06U `mode=ro` / `query_only` opener and read-only audit once. It
   reconstructs the exact committed sequence-4 head, selected child CLAIM and
   START events, publication status, and untouched sibling/parent facts. It
   shows the child is still unfinished (`RUNNING` where that is the actual
   observed state) and emits no success, authorization, GREEN, or recovery
   claim. The reader adds no events, rows, files, or repeated work.
5. Compare the complete relevant durable row/count snapshot and publication
   file evidence before/after the read. If 06U refuses a real SQLite journal
   state, prove the refusal and zero writes without recovery or cleanup of
   database sidecars.
6. Preserve every frozen 05D and 06U test/guard. Add the smallest necessary
   test guards for process ownership, teardown, scope, transport, and embedded
   reader compilation. No broader local suite or CI lane.
7. Local Linux validation: exact 05D interruption regression, exact 06U
   opener and post-exit audit regressions, this new scenario, directly affected
   ownership/scope/transport guards, embedded compile, Ruff, and diff check.
   Report test counts only. Stop for Codex review of the exact implementation
   SHA; Claude Code must not self-approve. Merge only after independent
   exact-head Codex review PASS and green exact-head Linux `focused-tests`,
   `v3-characterization`, and `full-suite` checks.

## Review and delivery gate

Codex owns this plan and reviews the final diff adversarially. Claude Code
(GLM) implements within the frozen boundaries and addresses concrete findings.
After local validation, implementation author and independent reviewer are
recorded against the exact feature SHA. Merge only to `v3`; no master/V3
cross-merge. On completion, hand off the exact evidence in new comments on
#143 and #181 without editing prior comments. Clean up only this batch's exact
remote branch and temporary Linux path; preserve the Windows clone as a full
archive. Do not start a subsequent V3 item.

## Implementation and validation record

Factual record of the initial implementation; no claim of Codex review
PASS, CI PASS, commit, or merge is made or implied.

- Initial implementation author: Claude Code, using the
  operator-configured GLM model, from the working tree at the exact
  base above on `codex/v3-06v-prefect-interrupted-durable-audit`; the
  work is left uncommitted and the isolated working-tree diff is the
  review target.
- Changed paths (and nothing else):
  - `tests/test_v3_sidecar_prefect_poc.py` (additive only — the one
    Linux-only 06V scenario, its embedded lightweight writer and
    fresh-interpreter reader programs, its fixed marker/classification
    constants, its fixed allowlist child-environment builder, and its
    writer repository-open guard (the writer's embedded exact allowlist
    mirror that classifies every recorded open in-process, plus the
    parent's two bounded-count marker assertions); every existing
    test, guard, helper, and constant is byte-unchanged);
  - this ADR (this record).
- The interrupted writer is a **lightweight isolated writer**, not the
  Prefect executor: one plain interpreter in one test-owned session
  (the 05D spawn shape), with no Prefect lifecycle, flow, task,
  runner, API server, socket, or subprocess — the scenario is durable
  audit after a real process interruption and makes no Prefect
  runtime-recovery claim. The writer seeds the isolated V3 store with
  the same fixed synthetic parent/claim/start/intent prefix and the
  same genuine producer→assembler→evidence-publication manifest seed
  the 06O executor's pre-schedule seed commits, then drives the
  existing 06A port fixture's module-private
  `_spawn_provider_outcome_once` with the frozen
  `spawn_completion_child_registration` request value, so the complete
  genuine prefix chain (c3b proof, c3c completion, C4A intent, C4B1
  request, C4B2 outcomes, C4C1 inventory, C4C2 sequence-4 completion,
  D4B2B2B publication of both units, D4C2 registration of both
  children, D4C3 claim, D4C4 START) commits through the unchanged real
  seams exactly as in the 06N–06P lifecycle.
- The fixed hold seam wraps only the
  `trader.application.sidecar_child_start.start_sidecar_child_job`
  module attribute inside the child process: the unchanged real D4C4
  seam runs first (the earlier wrong-token START rejection propagates
  through the wrapper untouched), and only after it returns with the
  STARTED disposition does the wrapper prove the boundary facts
  in-process — the sequence-4 spawn/completed checkpoint head, the
  selected child's identity, exactly two events, RUNNING attempt-1
  with its held lease, the untouched SCHEDULED zero-event sibling, the
  table counts `[3, 4, 2, 4, 1]`, both units' publication presence and
  the root identity — record the transaction/connection boundary
  (`store_transaction_active: false`, the durable transaction closed;
  `store_connection_usable: true`, the writer's one open store
  connection remained open), write the one fixed marker, and block
  forever before any next store write or external operation. The
  fixture's post-START code (its result verification, the exact START
  replay, 06Q/06R/06S/06T) never runs; the hold path has no `finally`
  at all, so the abrupt kill leaves the connection exactly as open as
  it really was.
- The parent follows the 05D exact-identity protocol: the marker is
  observed within the frozen 240 s bound while the writer is held; the
  `/proc` group inventory is proven to hold exactly the one
  test-created writer (and the marker's empty socket list proves the
  same fact from inside); exactly one SIGKILL is delivered to that one
  owned group; the writer PID and the whole group are proven gone
  within the frozen 15 s bounds before any post-exit store open; the
  marker is byte-identical afterwards, no writer-error file exists,
  and both writer logs are empty.
- The fresh-interpreter reader attempts the unchanged 06U `mode=ro` /
  `query_only` opener before any raw SQLite connection: in the
  ordinary branch it invokes the unchanged
  `audit_sidecar_prepare_spawn_evidence_full_batch` exactly once and
  proves the frozen full-batch classification, the leased RUNNING
  attempt-1 parent, the sequence-4 head, both expected tasks, the
  two-unit spawn batch, the selected child's exactly two CLAIM/START
  events with its unfinished RUNNING status and held lease, and the
  completely untouched SCHEDULED sibling — with the five table counts,
  the store-file sibling-name set, the byte digests of the store and
  every matching sidecar entry, and the publication root's complete
  file-digest set equal before and after the one call. In the refusal
  branch (a genuine journal/WAL/SHM state the frozen opener rejects)
  it proves the fixed refusal plus byte-for-byte zero writes and
  repairs, checkpoints, removes, and reopens nothing. Only fixed
  classifications/counts and the two synthetic child ids cross the
  interpreter boundary.
- Observed pinned state: the abruptly killed writer held a committed,
  closed transaction over the ordinary rollback-journal store, so no
  `-journal`/`-wal`/`-shm` sibling existed after the kill — the
  ordinary opener/audit branch above is the characterized state of the
  pinned run (measured both inside the scenario and by an isolated
  one-off probe of the killed writer's state root); the refusal branch
  is implemented and fail-closed but was not the observed state.

Local Linux validation used the isolated Ubuntu 24.04 WSL distribution
(Python 3.12.3), a persistent task-specific virtual environment
(`~/.venvs/v3-06v`, the pinned `dev` + `v3-prefect-poc` extras —
Prefect 3.8.8, pytest 9.2.0, SQLAlchemy 2.0.44, FastAPI 0.154.0), and
this exact clone as the working tree with the test temp roots
redirected to the distro's native `/tmp`. Bytecode output and pytest's
cache provider were disabled.

- `python -m py_compile` over the one changed Python file — passed.
- Ruff over the one changed Python file — passed.
- Consolidated scoped `pytest -q -p no:cacheprovider -rs` — the exact
  05D interruption regression, the combined 06N–06U lifecycle test
  including its 06U post-exit full-batch audit step, this new 06V
  scenario, the four frozen fixture import/honesty/stdin/
  production-import guards, and the 06A repository-open allowlist
  guard — **8 passed, 95 deselected in 45.43 seconds**.
- The exact 06U opener regression suite
  (`tests/test_v3_sidecar_prepare_spawn_audit_read_open.py`) —
  **32 passed in 2.69 seconds**.
- `git diff --check` — passed.

No full local suite, no CI lane or configuration change, no other WSL
distribution (`auto-polymarket-v3-ci` untouched), and no other
checkout was used. Pending: the independent exact-head Codex review of
the exact implementation SHA and the exact-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` checks required by the review
gate. Claude Code (GLM) did not self-approve, did not commit, and this
record asserts no review PASS, CI PASS, or merge.

## Revision record after the first independent Codex review

2026-12-02, same day, still uncommitted; the independent review did
not pass and this record claims no PASS. Every blocking finding was
addressed inside the same additive block of the same two changed
paths; no frozen 05D/06A–06U test, guard, helper, or constant, no
production source, no CI or configuration file was touched, and the
test-file diff remains one purely additive hunk.

- **P1 preservation (refusal branch)** — the refusal outcome is now a
  fixed preserve-evidence fact tracked from the reader JSON to the
  parent: on the genuine fixed refusal with proven byte-for-byte
  zero writes, the entire state root (store, sidecars, publication
  root, logs) is retained exactly as interrupted — no deletion,
  journal clearing, checkpoint, repair, or writable fallback — and the
  bounded teardown runs only for the ordinary clean state (rechecked
  on disk after the revalidated passing run: the ordinary branch's
  state root was removed). The preserve flag follows the refusal
  classification itself, not the sidecar count, because the frozen
  opener's refusal contract includes sibling-less shapes (an
  unsupported/WAL header).
- **P2 path IPC** — the marker's `repo_opens` path list is gone. The
  writer classifies every audit-hook open in-process against an
  embedded exact mirror of the frozen 06A repository-open allowlist
  plus the writer chain modules and emits only two bounded counts
  (`repo_opens_allowed_count`/`repo_opens_refused_count`); the parent
  asserts allowed ≥ 1 and refused == 0. No path — absolute, relative,
  or normalized — crosses the writer boundary in either direction
  (the parent-side path-allowlist helper was removed together with
  the path surface it consumed).
- **P2 error output** — every raw subprocess stderr/stdout tail,
  traceback text, exception message, and temporary/repository path
  left the assertions and cleanup messages: the not-ready failure now
  reports fixed stage/status booleans only, the embedded-reader
  boundary failure reports one fixed stage/classification pair (never
  `completed.stderr`), the final reap-failure message reports fixed
  labels plus `state_root_preserved=yes` (never the root path), and
  the scenario surface scan no longer embeds log tails (both writer
  logs are already proven byte-empty by direct assertion).
- **P1 refusal catch** — the fixed-refusal catch now wraps the
  context-manager ENTRY scope (the `with` statement, where the frozen
  `@contextlib.contextmanager` opener actually performs every open
  and raises every fixed refusal — sidecar sibling, WAL header,
  staged connect refusals), before any raw SQLite connection; the
  same exception classes raised only after entry (audit composition
  or raw count reads) are re-raised as genuine failures, never
  classified as the opener refusal.
- **P1 credential isolation** — neither child inherits the ambient
  environment. One fixed allowlist builder gives the writer and the
  reader only: `PATH` (the one required executable/runtime value),
  task-owned `HOME`/`TMPDIR` roots beneath the scenario's own state
  root, and bytecode suppression; the writer additionally receives
  exactly the five 05A/06U isolated `PREFECT_` pins scoped to that
  root (and still re-pins them in-process before the fixture load),
  the reader only the repository `PYTHONPATH`. No credential, API,
  token, private-key, proxy, cloud, or user-config variable passes
  into either child.
- **Writer failure file** — the exception path no longer writes
  `traceback.format_exc()`; `writer-error.txt` now carries one fixed
  failure stage plus the failure's class name only (no traceback,
  message, path, or value), matching the existing class-only stderr
  excepthook discipline; the parent reads only the file's existence.
- **Branch/reap recheck** — the ordinary branch still proves the five
  table counts, the store-file sibling-name set, the store/sidecar
  byte digests, and the publication-root digest set equal before and
  after the one audit call; the refusal branch proves the same
  equality (zero writes, sidecars intact); the writer group is proven
  fully reaped (process-gone plus group-reaped) before the reader
  starts and again before cleanup; all signaling stays on the one
  retained owned group (`killpg` of the session leader, at most one
  re-signal in the finalizer).

One-off refusal-branch probe (outside the diff, the same one-off
discipline as the initial state probe): the exact embedded reader
source extracted from the test module was run against two synthetic
opener-refused states — a plain store-named file with a hot `-journal`
sibling, and a WAL-header file. Both exited 0 with exactly
`{"audit_classification": "opener_refused_read_only_zero_writes",
"sidecar_sibling_count": N}` (N = 1 and 0 respectively; the parent now
bounds the count to [0, 3]) and left every probed file byte-identical
— empirically confirming the revised entry-phase catch, the fixed
output shape, zero writes, and the sibling-less refusal shape that
motivated preserving evidence on the classification alone.

Scoped revalidation (same isolated Ubuntu 24.04 WSL distribution, the
same `~/.venvs/v3-06v` environment, the same clone, native `/tmp`
temp roots, bytecode and cache provider disabled), run after all
revisions:

- `python -m py_compile` over the one changed Python file — passed.
- Ruff over the one changed Python file — passed.
- Consolidated scoped `pytest -q -p no:cacheprovider -rs` over the
  exact same eight tests (05D interruption regression, combined
  06N–06U lifecycle including the 06U post-exit audit step, this 06V
  scenario, the four frozen fixture import/honesty/stdin/
  production-import guards, the 06A repository-open allowlist guard)
  — **8 passed in 65.72 seconds**; the 06V run again observed the
  ordinary opener/audit branch.
- The exact 06U opener regression suite
  (`tests/test_v3_sidecar_prepare_spawn_audit_read_open.py`) —
  **32 passed in 2.80 seconds**.
- `git diff --check` — passed.

Still pending and unchanged: the independent exact-head Codex review
of the revised diff, and the exact-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` checks. Claude Code (GLM) did
not self-approve, did not commit, and asserts no review PASS, CI PASS,
or merge.

## Revision record after the second independent Codex review

2026-12-02, same day, still uncommitted; the second independent review
of the first revision did not pass (REQUEST CHANGES) and this record
claims no PASS. Both blocking findings were addressed inside the same
additive block of the same two changed paths; no frozen 05D/06A–06U
test, guard, helper, or constant, no production source, no CI or
configuration file was touched, and the test-file diff remains one
purely additive hunk.

- **P1 fail-closed socket boundary (writer and reader)** — the
  writer's audit hook no longer records a destination host and no
  longer allows the connect to proceed. Both the writer and the fresh
  post-interruption reader now fail closed at the Python audit
  boundary BEFORE any socket connection can occur: the hook raises
  the one fixed value-free error (`RuntimeError`, constant message
  "V3-06V socket connect refused by audit boundary") and increments a
  bounded refusal counter; the destination address is never read,
  recorded, or emitted anywhere (not into the error, the marker, the
  result JSON, any log, or the parent). The reader installs its hook
  before any import of repository code. The marker key
  `socket_destinations` (a host list) is replaced by the one bounded
  count `socket_connect_refused_count`; both reader output shapes
  (ordinary and refusal) carry the same count, and the parent asserts
  it equals 0 — the fixed count/boolean proof of zero connect
  attempts. The 06A fixture path is unchanged and the fixture's
  provider stub remains in-memory, so no network is needed or
  possible on the passing path; any attempted connect now fails the
  owning child instead of silently succeeding.
- **P1 preservation default after the interruption** — the parent no
  longer starts the post-read phase with `preserve_evidence=False`
  waiting for a recognized refusal to flip it. Preservation is now
  the DEFAULT, set immediately after the writer is proven gone and
  the whole group reaped (before the post-kill marker/log assertions
  and before the reader starts). Every failure after the
  interruption — a reader process failure, a raw opener failure, an
  audit error, an unexpected classification, or any later assertion
  — enters `finally` with preservation on and retains the entire
  interrupted state root; no DB file, sidecar, publication-root file,
  or log is deleted or changed after an opener/read failure. The flag
  returns to `False` (the bounded teardown) at exactly one point:
  after the complete ordinary read-only audit returned, passed its
  exact expected classification and exact observation dict (whose
  zero-write proof is the reader's own before/after digest equality
  behind the checked exit code), and the post-read banned-token
  surface scan passed. The refusal branch keeps the default (its
  explicit `preserve_evidence = True` assignment was removed as
  redundant).
- **Comment accuracy** — the pre-interruption not-ready failure
  comment no longer claims the root is preserved on that path (it is
  not: that failure still owns the bounded teardown); the ownership,
  refusal-branch, and finalizer comments were rewritten to the new
  default-preservation and fail-closed-socket semantics.

Scoped revalidation after both revisions (same isolated Ubuntu 24.04
WSL distribution, the same `~/.venvs/v3-06v` environment, the same
clone, native `/tmp` temp roots, bytecode and cache provider
disabled):

- `python -m py_compile` over the one changed Python file — passed.
- Ruff over the one changed Python file — passed.
- Consolidated scoped `pytest -q -p no:cacheprovider -rs` over the
  exact same eight tests (05D interruption regression, combined
  06N–06U lifecycle including the 06U post-exit audit step, this 06V
  scenario, the four frozen fixture import/honesty/stdin/
  production-import guards, the 06A repository-open allowlist guard)
  — **8 passed in 55.50 seconds**; the 06V run again observed the
  ordinary opener/audit branch.
- A solo rerun of the 06V scenario — **1 passed in 8.82 seconds**,
  with the release point rechecked on disk inside the same distro
  session: the interrupted state root was removed after the fully
  validated ordinary branch (only the scenario's separate
  writer-cwd directory remains under the test's temp root).
- One-off probes (outside the diff, the same one-off discipline as
  the prior revision's probes), both against the exact embedded
  reader source extracted from the test module by AST: (1) a
  synthetic hot-journal refusal state exited 0 with exactly
  `{"audit_classification": "opener_refused_read_only_zero_writes",
  "sidecar_sibling_count": 1, "socket_connect_refused_count": 0}`
  and no host anywhere in the output; (2) the same exact source with
  one deliberate `socket.create_connection(("192.0.2.1", 9), 2)`
  spliced immediately after the hook installation refused the
  connect BEFORE the connection — the caught error was exactly the
  fixed `RuntimeError` with the constant message, the destination
  host appeared in neither the error nor any output, and the
  emitted count showed `socket_connect_refused_count: 1`.
- The exact 06U opener regression suite
  (`tests/test_v3_sidecar_prepare_spawn_audit_read_open.py`) —
  **32 passed in 2.87 seconds**.
- `git diff --check` — passed.

Still pending and unchanged: a NEW independent exact working-tree
review is required for this revised diff (the prior review was
REQUEST CHANGES and does not carry over), together with the
exact-head Linux `focused-tests`, `v3-characterization`, and
`full-suite` checks. Claude Code (GLM) did not self-approve, did not
commit, and asserts no review PASS, CI PASS, or merge.

## Revision record after the third independent Codex review

2026-12-02, same day, still uncommitted; the third independent
review (the re-review of the second revision) returned REQUEST
CHANGES and this record claims no PASS. All four blocking findings
were addressed inside the same additive block of the same two changed
paths; no frozen 05D/06A–06U test, guard, helper, or constant, no
production source, no CI or configuration file was touched, and the
test-file diff remains one purely additive hunk.

- **P1 preservation on every pre-ready failure** — preservation now
  defaults ON from before any child is launched: `preserve_evidence`
  is initialized `True` before the writer Popen, because the
  finalizer may have to kill a still-running writer after a marker
  timeout or any early failure — possibly while the writer is inside
  a write, leaving a hot journal on disk — and no failure path may
  reach the bounded teardown and delete that state. The redundant
  post-reap `preserve_evidence = True` assignment was removed; the
  one release to `False` remains exactly after the complete ordinary
  fresh-interpreter audit has passed the fixed output-schema
  validation, matched its exact expected observation, and carried its
  zero-write evidence (with the post-read banned-token surface scan).
  The refusal branch and every failure at any point from launch to
  release keep the root; the pre-ready, post-reap, and finalizer
  comments and the scenario docstring were rewritten to the
  from-launch default (the prior "pre-interruption failure still owns
  the bounded teardown" comment was wrong from this round on and is
  gone).
- **P1 durable binding correlation** — the reader no longer merely
  echoes the argv child ids: inside the same 06U read-only repository
  context, the existing `read_durable_prepare_spawn_audit_scene` read
  port re-derives the durable v14 child-job binding batch once, and
  the reader proves the ordered binding child ids equal the marker/
  argv order exactly (the selected id IS the ordinal-1 binding child,
  the sibling the ordinal-2 binding child), the selected binding's
  actual event kinds are exactly CLAIM then START, and the sibling
  binding carries no events — fixed kind members only; event
  payloads, fingerprints, and the claim token stay strictly private,
  and no kind list is ever emitted. The writer now also proves
  in-process, before any marker write, that the selected START
  command id equals `policy.candidates[0]`'s id (the plan's selected
  ordinal-1 unit); any mismatch fails the writer with one fixed
  value-free error before the hold, so the parent observes only the
  fixed not-ready failure.
- **P1 fixed failure/output surfaces** — the writer-log emptiness
  assertions are now fixed boolean/stat-size checks (an unexpected
  log tail can never enter a pytest assertion diff), and the reader's
  stdout is consumed only through a new fixed schema validator:
  malformed JSON raises one fixed label, the reader timeout (whose
  exception text carries argv paths) is converted to one fixed label,
  and the validator requires one of the two exact key sets, exact
  scalar types, the fixed classification/status allowlists, bounded
  counts, exact booleans, and the two synthetic id shapes equal to
  the argv order — all before any parent assertion consumes the
  value. Every assertion that previously embedded the raw
  `entry`/`post_exit` objects, a marker key list, or an unvalidated
  child id now reports one fixed stage/field label only; the
  preserved state root keeps the actual bytes for diagnosis on every
  one of those failures.
- **P1 DNS blocked at the same boundary** — both children's audit
  hooks now block `socket.getaddrinfo` as well as `socket.connect`,
  before any external activity can occur (DNS resolution previously
  ran un-hooked ahead of the refused connect); neither handler reads
  or records any host argument, and the one bounded count became two
  — `socket_getaddrinfo_refused_count` beside
  `socket_connect_refused_count` — across the marker key set, both
  reader output shapes (ordinary and refusal), the fixed schema, and
  every parent assertion, both pinned at zero.

Scoped revalidation (same isolated Ubuntu 24.04 WSL distribution,
the same `~/.venvs/v3-06v` environment — Python 3.12.3, Prefect
3.8.8, pytest 9.2.0, SQLAlchemy 2.0.44 — the same clone, native
`/tmp` temp roots, bytecode and cache provider disabled), run after
all four revisions:

- `python -m py_compile` over the one changed Python file — passed
  (the two embedded child programs were additionally extracted and
  compiled at edit time; both compile inside the passing scenario).
- Ruff over the one changed Python file — passed.
- Consolidated scoped `pytest -q -p no:cacheprovider -rs` over the
  exact same eight tests (05D interruption regression, combined
  06N–06U lifecycle including the 06U post-exit audit step, this 06V
  scenario, the four frozen fixture import/honesty/stdin/
  production-import guards, the 06A repository-open allowlist guard)
  — **8 passed, 95 deselected in 96.48 seconds**; the 06V run again
  observed the ordinary opener/audit branch, now carrying the
  binding-correlation scene read, both zero socket-refusal counts,
  and the schema-validated ordinary output.
- The exact 06U opener regression suite
  (`tests/test_v3_sidecar_prepare_spawn_audit_read_open.py`) —
  **32 passed in 3.20 seconds**.
- `git diff --check` — passed.
- On-disk recheck in the same distro session: the interrupted state
  root was again removed after the fully validated ordinary branch —
  only the scenario's separate empty writer-start directory remains
  under the test's temp root.
- The refusal branch again remained implemented-and-fail-closed but
  unobserved (the pinned run again took the ordinary branch); no new
  one-off probes were run this round.

Still pending and unchanged: a NEW independent exact working-tree
review is required for this revised diff (the prior re-review was
REQUEST CHANGES and does not carry over), together with the
exact-head Linux `focused-tests`, `v3-characterization`, and
`full-suite` checks. Claude Code (GLM) did not self-approve, did not
commit, and asserts no review PASS, CI PASS, or merge.

## Revision record after the fourth independent Codex review

2026-12-02, same day, still uncommitted; the fourth independent
review (of the third revision's working tree) returned REQUEST
CHANGES on exactly two residual P2 findings and this record claims
no PASS. Both findings were addressed inside the same additive block
of the same two changed paths; no frozen 05D/06A–06U test, guard,
helper, or constant, no production source, no CI or configuration
file was touched, and the test-file diff remains one purely additive
hunk.

- **P2 wait-site timeout surface** — both direct
  `writer.wait(timeout=...)` calls in the main parent sequence (the
  primary wait after the one SIGKILL and the defensive second wait)
  now catch `subprocess.TimeoutExpired` and raise one AssertionError
  carrying fixed stage/status labels only
  (`stage=writer-exit-wait`/`stage=writer-exit-wait-defensive`,
  `status=writer-exit-timeout`), chained `from None`:
  `TimeoutExpired`'s own text formats the writer's full argv
  (temporary/repository paths) and any captured pipe output, so no
  argv, path, pipe output, message, or process object can reach a
  pytest failure surface from either site. The `finally` below still
  owns the identical bounded cleanup (its own wait already swallowed
  timeouts), and the from-launch preservation default keeps the whole
  interrupted state root on that failure exactly as before. The
  committed 05D sequence is untouched.
- **P2 resolution/listener coverage of the socket boundary** — both
  Python audit hooks (the writer's and the fresh-interpreter
  reader's) now block every name/reverse-name resolution entry
  point, not just `socket.getaddrinfo`: the blocked event set is
  `socket.getaddrinfo`, `socket.gethostbyname`,
  `socket.gethostbyname_ex`, `socket.gethostbyaddr`, and
  `socket.getnameinfo`, each refused BEFORE any resolution with the
  one fixed value-free error ("V3-06V socket name resolution refused
  by audit boundary") and no host argument ever read, recorded, or
  emitted. Because this scenario starts no service, the listener
  side is blocked too: the `socket.bind` audit event is refused with
  the fixed listener error, and `socket.socket.listen` — for which
  CPython raises no audit event at all (verified empirically on the
  pinned platform) — is refused by a fixed guard installed on the
  method itself beside each hook, before any import of application
  or repository code. The two counts became three bounded counts —
  `socket_resolver_refused_count` (all five resolution events),
  `socket_connect_refused_count`, and
  `socket_bind_listen_refused_count` (the bind audit event plus the
  listen-method guard) — across the marker key set, both reader
  output shapes (ordinary and refusal), the fixed output schema, and
  every parent assertion, all pinned at zero in the ordinary run.
  Two platform facts measured on the pinned Ubuntu 24.04 /
  Python 3.12.3 environment before implementation: CPython routes
  `gethostbyname_ex` through the `socket.gethostbyname` audit event
  (blocking that event refuses it before resolution), and
  `socket.listen` raises no audit event (hence the method guard).
- **Production-free boundary self-check** — a new Linux-only test
  (`test_v3_06v_socket_boundary_refuses_resolution_and_listeners`)
  runs one production-free child: a plain `python -` stdin program
  that imports only the standard library (no repository module, no
  Prefect, no fixture, no store) in the same fixed scrubbed
  allowlist child environment, installs its copy of the same
  fail-closed boundary, and makes exactly one safe one-off call to
  every blocked entry point — the five resolution functions, a
  numeric-address connect, a loopback bind, and a listen. Each call
  is refused before any network activity or listener can exist (the
  audit event precedes the syscall; the listen guard precedes the
  method body), and the child accepts only the exact fixed error
  text for each, emitting one fixed classification plus the three
  bounded counts (5/1/2) — never a destination, host, address, or
  event argument. The parent consumes that stdout only through a
  fixed schema (exact key set, the fixed classification, bounded
  ints, then the exact frozen counts), with the timeout/nonzero/
  malformed-JSON boundaries reporting fixed stage/classification
  labels only, `from None`, exactly like the 06V reader boundary.

Scoped revalidation (same isolated Ubuntu 24.04 WSL distribution,
the same `~/.venvs/v3-06v` environment — Python 3.12.3, Prefect
3.8.8, pytest 9.2.0, SQLAlchemy 2.0.44 — the same clone, native
`/tmp` temp roots, bytecode and cache provider disabled), run after
this revision:

- `python -m py_compile` over the one changed Python file — passed.
- Ruff over the one changed Python file — passed.
- A solo first run of the new self-check — **1 passed in 4.86
  seconds** (all eight one-off calls refused with the exact fixed
  errors; counts exactly 5/1/2).
- Consolidated scoped `pytest -q -p no:cacheprovider -rs` over the
  exact prior eight tests (05D interruption regression, combined
  06N–06U lifecycle including the 06U post-exit audit step, this 06V
  scenario, the four frozen fixture import/honesty/stdin/
  production-import guards, the 06A repository-open allowlist guard)
  plus the new socket-boundary self-check, by explicit node id —
  **9 passed in 54.56 seconds**; the 06V run again observed the
  ordinary opener/audit branch, now with all three socket-refusal
  counts pinned at zero (the extended boundary refutes nothing on
  the ordinary writer path: no resolution, connect, bind, or listen
  event ever fired), and both hardened wait sites executed normally.
- The exact 06U opener regression suite
  (`tests/test_v3_sidecar_prepare_spawn_audit_read_open.py`) —
  **32 passed in 3.10 seconds**.
- `git diff --check` — passed; the test-file diff remains one purely
  additive hunk and nothing is committed.

Still pending: a NEW independent exact working-tree review is required
for this revised diff; the fourth review returned REQUEST CHANGES and
does not carry over. Exact-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` checks remain required after
review and commit.

## Fifth review finding and latest revision

The new independent review returned REQUEST CHANGES on a P2 gap:
UDP `sendto`/`sendmsg` can transmit to a numeric destination without
DNS, connect, or bind. The finding was verified at the writer, reader,
and self-check boundaries. During the requested GLM revision, Claude's
CLI returned an explicit 429 stating the configured five-hour usage
limit was reached, and the writer process had stopped. Under the
project's documented quota-exhaustion exception, the primary agent
completed the unfinished narrow test-fixture change; no production
source or out-of-scope file was touched.

The writer and reader install fixed, value-free guards on
`socket.socket.sendto` and, when present, `socket.socket.sendmsg`
before importing repository code. Both refuse before the method body
can perform a syscall, read no destination/address arguments, and add
only one bounded datagram-refusal count to their existing fixed
outputs. The production-free self-check installs the same guards and
attempts a numeric documentation-address `sendto` plus `sendmsg` when
available; its exact fixed error and bounded count schema verifies
the refusal before any datagram can be sent. On the pinned Linux
runtime both calls were refused (datagram count 2), alongside the
existing resolver/connect/listener checks (5/1/2). The self-check's
fixed output schema and exact count assertion include this new count.

Latest scoped validation in the isolated clone on Ubuntu 24.04,
`~/.venvs/v3-06v` (Python 3.12.3, Prefect 3.8.8, pytest 9.2.0,
SQLAlchemy 2.0.44), with native `/tmp` roots and cache provider
disabled:

- `py_compile` for the changed test file — passed.
- Ruff for the changed test file — passed.
- The production-free socket boundary self-check alone — **1 passed
  in 5.47 seconds**.
- The exact scoped 9-test regression set (05D interruption, combined
  06N–06U lifecycle including the 06U post-exit audit step, 06V
  interruption audit, socket boundary, four
  frozen fixture/import guards, and the 06A repository-open allowlist)
  — **9 passed in 92.31 seconds**.
- The full 06U strict opener suite — **32 passed in 3.39 seconds**.
- `git diff --check` — passed. Only this test block and this ADR are
  changed; the test addition remains one additive hunk and is
  uncommitted.

The independent read-only working-tree review returned **PASS — NO
FINDINGS** on this revision, including the datagram coverage and all
prior findings. The code remains uncommitted at this record; exact
commit-SHA review is still required after committing. CI and merge
remain pending.

## CI failure investigation and current revision

The first exact-head CI run (`46817038394`, attempt 1) and one permitted
rerun of that same unchanged SHA both failed the focused job at the
V3-06V durable-start marker assertion. In each captured failure,
`writer_exited=True`, the failure marker was absent, and the captured
stderr was empty. The test previously did not include the child's return
status in the fixed failure summary, so the CI evidence does not establish
whether the child exited normally or was terminated by a signal. The
unchanged-SHA rerun was canceled by GitHub; a later same-SHA attempt again
failed the same assertion. No further same-SHA retries are authorized or
planned. `v3-characterization` and `full-suite` were green on that run.

Local diagnosis used an isolated Python 3.12.14 reproduction environment
with the CI focused-test ordering and the `.[dev,v3-prefect-poc]` extras.
The V3-06V case passed alone. In the exact focused-test ordering, V3-06V
also passed; that local run ended with one unrelated existing V3-06H
process-census assertion failure (581 passed, 1 failed). This distinguishes
the observed local failure from the CI V3-06V failure but does not identify
the CI child's exit cause. Resource pressure on the constrained runner is
only a hypothesis, not a measured fact.

Commit `348160ecd8bf40ee7518d7dc3ab365c985fd0429` added a pre-launch
`gc.collect()` / optional glibc `malloc_trim(0)` headroom attempt and fixed
exit telemetry. The subsequent exact-head CI run (`46877875325`) disproved
the resource-pressure hypothesis: the V3-06V writer again exited before
the ready marker with `writer_exit_class=signal`,
`writer_exit_code=-11` (SIGSEGV), no failure marker, and empty stderr. The
same run completed 581 other focused tests; `v3-characterization` and
`full-suite` were still pending at the time of this record. The fixed
telemetry was useful, but heap trimming did not fix the failure.

The focused job log identifies the runner as the self-hosted
`auto-polymarket-v3-ci-wsl01`, running setup-python CPython 3.12.14. Its
`LD_LIBRARY_PATH` points at the tool-cache Python `lib` directory. The
V3-06V allowlist child environment copied `PATH` but omitted this loader
path, while launching that same tool-cache executable with its 3.12.14
stdlib and extension modules. The existing 05E3 scheduler ADR and probe
document this exact runner failure mode: without `LD_LIBRARY_PATH`, the
3.12.14 executable falls back to the distribution's 3.12.3 shared core,
and the child can SIGSEGV on the first deferred Prefect import before any
Python traceback or marker exists. V3-06V's missing loader-path passthrough
matches that documented mechanism and the observed signal exactly. This is
the diagnosed cause, unlike the superseded memory-pressure hypothesis.

The current uncommitted revision removes the ineffective garbage
collection/heap-trim block. It preserves the fixed exit telemetry and
changes only the V3-06V test child-environment builder: when the parent has
`LD_LIBRARY_PATH`, the writer, reader, and production-free socket
self-check carry that same structural loader path alongside the existing
`PATH` and task-owned environment. No other ambient variables pass through.
A focused environment-builder regression checks preservation of that
loader path without starting a child. The existing read-only/audit,
ownership, preservation, transport, and deadline behavior is unchanged.

Current validation for the loader-path revision remains pending. Prior
validation on commit 348160 included Python 3.12.14 py_compile, Ruff,
`git diff --check`, the standalone V3-06V test, and the two-case V3-06V plus
32-test 06U opener run (34 passed); those results predate the loader-path
change. The final result of an earlier local exact-order run was not
retained by the execution tool and is not counted. The completed earlier
exact-order run did record V3-06V passing and the unrelated V3-06H
process-census failure noted above; it predates both the headroom and
loader-path revisions.

The independent working-tree PASS and exact-commit PASS on 348160 apply to
that reviewed commit only. They do not cover this loader-path correction.
A fresh independent review of the current working tree, followed by review
of its exact committed SHA, is required. The current PR head's
`focused-tests` check failed with the documented missing-loader-path
SIGSEGV; `v3-characterization` and `full-suite` were still in progress or
queued when this record was updated. After review and commit, push the
loader-path fix once and wait for fresh exact-head
`focused-tests`, `v3-characterization`, and `full-suite` results. Do not
merge while any required check is failing or incomplete.
