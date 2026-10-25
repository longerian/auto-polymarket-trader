# V3-05B — fixture-only Prefect runtime store and history ADR

Status: **FROZEN IMPLEMENTATION BOUNDARY**
Base: `v3` at `9e8e08f51af1c105dd1613732a9e84adb2b58594` (V3-05A, PR #476)
Behavior change: **yes — fixture/local-only operational history observation capability**
Production behavior change: **no**

## Decision

Extend the V3-05A local-only Prefect characterization by one bounded question:
can Prefect 3.8.8 retain and expose the terminal history of completed and
failed fixture flow/task runs across two independent OS processes, using one
explicit runtime state root, while all fixture domain state remains unchanged?

This is first a falsifiable characterization. Before adding an adapter or
claiming persistent history, prove that a first process can create both a
successful and a failed fixture flow/task run in the isolated local Prefect
mode, exit cleanly, and a fresh second process can read each run's flow/task
identity, terminal state, and failure details from the same Prefect-owned local
runtime store. The second process must be able to do so without contacting a
configured service, starting a standalone/persistent server, importing or
opening the V3 domain store, or relying on the first process's memory. Capture
the exact Prefect API/SQLite path and supported read-only query boundary from
the pinned 3.8.8 behavior. Do not infer durable history from a successful
first-process result or from an in-process object.

If direct local mode cannot satisfy the two-process read with a bounded,
verifiable and hermetic setup, stop implementation at this ADR plus a
characterization record of the exact unsupported behavior and evidence. Do
not add a bespoke database, hidden server, persistent daemon, deployment, or
production-shaped runtime to manufacture the result. Partial history is not a
PASS.

## Frozen scope and ownership

The only permitted capability is a fixture/local-only reader/characterization
of Prefect's own operational flow/task history. Use one explicit temporary
Prefect runtime state root that is physically distinct from the V3 domain
SQLite path, repository checkout, and production `data/` tree. Keep the V3-05A
injected read-only fixture port and its fixture-owned success/failure behavior;
do not broaden the port, add a business writer, or modify its domain meaning.

The Prefect store may contain operational run records only. It cannot create,
update, infer, or upgrade a `DomainJob`, checkpoint, sidecar semantic outcome,
or GREEN claim. Prefect `COMPLETED`, `FAILED`, a process exit code, and readable
failure text are operational observations, never business success or semantic
health.

The first and second process must each:

- start with every inherited `PREFECT_*` setting removed and only the exact
  local settings required by the frozen 05A isolation harness pinned;
- use a fresh empty working directory inside the same explicit temporary
  runtime root before the first Prefect import and for every Prefect settings
  construction/query, so cwd `.env`, `prefect.toml`, or `pyproject.toml` cannot
  override the store or API target;
- reject any external API URL and use loopback-only local service behavior
  when Prefect 3.8.8 internally requires an ephemeral API; any such process
  must be observed, bounded to this state root, and reaped before the owning
  process exits;
- make no request to a non-loopback address, read no credentials, and write no
  Prefect state into the repository or production `data/`.

Do not create a persistent Prefect server. The allowed server behavior, if
required by direct local orchestration, is Prefect's bounded ephemeral local
service only. Both OS processes must exit naturally; no retry, resume, worker,
deployment, schedule, or task replay is part of this slice.

## Allowed implementation surface

- `docs/architecture/2026-10-25-v3-05b-prefect-runtime-store-history-adr.md`
  — this frozen plan and a concise evidence/disposition appendix.
- `trader/runtime/sidecar_prefect_poc.py` — only an additive, narrow local
  read-only history observation surface if Prefect 3.8.8 characterization
  proves it safe and necessary; never import it from production/domain code.
- `tests/test_v3_sidecar_prefect_poc.py` — fixture-only characterization,
  process isolation, state comparisons, static dependency and leak guards.
- `.github/workflows/ci.yml` — only the existing focused POC job if the exact
  test selection needs a targeted addition; preserve every job timeout, suite
  selection, and the existing 35-minute full-suite budget.

No change to `pyproject.toml` is expected: V3-05A already pins the optional
`v3-prefect-poc` extra to Prefect 3.8.8 and its known-compatible FastAPI range.
If a new runtime dependency or a larger implementation surface appears
necessary, stop and report instead of expanding this ADR unilaterally.

## Explicit exclusions

No deployment, schedule, worker, retry policy, automatic resume, persistent
server, production entrypoint/wiring, V2/master edit, V3 domain or application
write, sidecar phase execution, DB/schema/migration, business-state lookup,
checkpoint append, Agent/Gateway call, runtime-profile trust decision,
C6a/d5d2 decision, semantic GREEN verification, or trading/strategy/research/
risk/approval/execution change. Do not access, enumerate, stat, open, copy,
move, or modify live `data/` or `data/trader.db`.

## Acceptance matrix

| Scenario | Required evidence | Domain and isolation expectation |
|---|---|---|
| Successful run survives process exit | Process A writes a fixture-only successful flow/task run; exits naturally. Process B reads that same run's stable IDs, flow/task names, and terminal states from the same isolated Prefect root. | Immutable fixture DomainJob and checkpoint prefix are value/byte equal before and after both processes. No semantic outcome/GREEN is emitted or inferred. |
| Failed run survives process exit | Process A records a fixed fixture exception with a synthetic secret marker; exits naturally. Process B reads FAILED flow/task state and the expected safe failure class/message. | Synthetic secret marker is absent from returned state, logs, exception surfaces, and captured process output. Domain/checkpoint snapshots remain equal. No retry or recovery occurs. |
| Restart/read-only boundary | Process B is a fresh interpreter with no inherited Prefect client/flow object; query is read-only and does not start task execution. It sees both terminal runs and does not alter their identity/state. | No domain store import/open/write; no business-side effect. |
| Store separation and hermeticity | Assert canonical Prefect DB/runtime root is beneath the explicit temp root and disjoint from repo, domain DB, and `data/`; capture opened files and network destinations in both children. Hostile `PREFECT_*`, external API URLs, and synthetic cwd config files cannot redirect either child. Any internal API bind is loopback only and its process is reaped. | No repo-local Prefect files, external service requests, credentials, or production data access. Test tree traversal prunes `data/` without listing/stat/open. |
| Cross-layer invariance | Compare fixture DomainJob/checkpoint bytes before and after both processes; inspect operational output for forbidden semantic result construction/promotion. | Prefect operational states never promote to DomainJob/checkpoint state or semantic GREEN. |
| Dependency and scope | Existing static import direction/optional-extra checks plus new static check that history reader is read-only and not imported by production modules. | No new normal-install dependency, schema, migration, production caller, or source outside this ADR's allowed surface. |
| Quality and CI | Focused POC tests, V3 characterization, Ruff, compile/diff/scope checks; exact PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` all pass. | Full-suite stays within its existing 35-minute budget; no timeout increase, skip, exclusion, or weakened selection. |

Any inability to prove one matrix row is a stop condition and must be reported
as a bounded finding, not papered over with a weaker claim.

## Codex-owned validation and review plan

Claude Code may implement only after this boundary is committed. Codex owns the
architecture and acceptance decisions, then independently adversarially
reviews the exact PR head, including the process boundary, effective Prefect
settings sources, actual persistent store path, API/network behavior, failure
redaction, static imports, and cross-layer invariance. Claude Code implements
any concrete findings. Codex records an explicit review PASS only after the
exact final head has no unresolved findings and local evidence is complete.

Required local evidence: Prefect 3.8.8 two-process characterization and focused
tests when the pinned compatible extra is available; Prefect-absent/static
collection path; hostile environment and cwd-config isolation; Ruff, compile,
diff and scope checks. Do not run or expand the full local suite: the prior 05A
full-suite run consumed 34m54s of its 35-minute budget. The exact-head Linux CI
run is the required full-suite evidence. If it times out, diagnose the specific
regression and use a small targeted correction; do not weaken, skip, or extend
the suite.

Merge is allowed only after Codex review PASS, all required local checks pass,
and all three exact-head Linux CI jobs are green. The merge target is `v3`
only. Then update #143 and #181 with consumed/unconsumed semantics, fast-forward
the main checkout cleanly, and safely remove this feature worktree/branch while
preserving ignored and untracked files and never touching `data/`.

## Consumed and unconsumed semantics

Consumed only if proven: fixture/local Prefect flow/task terminal history can
be read after process exit from one isolated, explicitly located Prefect-owned
runtime state root; success/failure and failure details are operationally
observable while fixture domain state is unchanged.

Still unconsumed: production Prefect store topology or service, deployment,
scheduling, workers, retries, crash recovery, automatic resume, real sidecar
execution, domain writes/checkpoint progression, semantic outcome validation
or GREEN, Agent/Gateway/runtime trust, cutover, and all V2/production/trading
behavior. If the characterization gate fails, nothing beyond this ADR is
consumed.

## Evidence and disposition appendix (characterization record)

**Verdict: PASS.** The falsifiable two-process question this ADR froze was
measured before any implementation was added, with a standalone probe outside
the repository (both children owned the identical 05A isolation protocol:
every inherited `PREFECT_*` override scrubbed, exactly five pins, isolated
empty working directory entered before the first Prefect import, audit hooks
on sockets and repository opens, ephemeral service drained and reaped before
natural exit). Process A created one COMPLETED and one FAILED fixture
flow/task run and exited with code 0; a fresh process B read both runs back.
The shipped test then reproduced the same boundary with the implemented
reader surface.

Measured facts, pinned Prefect 3.8.8 (local probe environment: Windows 10,
CPython 3.14.2, prefect 3.8.8, fastapi 0.154.0 in a throwaway pin-only
dependency directory; the exact-head Linux focused CI run on Python 3.12 is
the required corroborating evidence and asserts the same boundary):

1. **Store path and persistence.** The runtime store is
   `sqlite+aiosqlite:///<PREFECT_HOME>/prefect.db`. After process A exited,
   the file held `flow=1, flow_run=2, task_run=2` rows (verified by an
   offline read-only sqlite count before B started) and B's reads did not
   change those counts. Both processes resolved the identical connection
   URL with `PREFECT_API_URL` unset (no configured service).
2. **Read path requires the bounded ephemeral service.** In 3.8.8,
   `get_client()` with no API URL and ephemeral mode enabled auto-starts
   Prefect's bounded ephemeral loopback service (`sys.executable -m uvicorn
   --factory prefect.server.api.server:create_app --host 127.0.0.1`, dynamic
   port) — there is no serverless in-process ASGI read path for the
   orchestration client in this version. Each process observed its service
   loopback-only and reaped it before exit; both exited naturally with code
   0 and no surviving non-daemon threads.
3. **Supported read-only query boundary.** The run-filter endpoints require
   an integer `limit` (an explicit null is a 422). `/flows/filter` types its
   filter parameters non-Optional, so the client's always-present nulls are
   rejected unless every filter object is supplied — and with them supplied
   it still returned an empty result for every shape tried (name `any_`,
   name `like_`, empty object) against a store that provably held the flow.
   `FlowFilterName(any_)` matched nothing on the run endpoints either, while
   an exact `like_` flow-name filter works on `/flow_runs/filter` and
   `/task_runs/filter`; persisted task-run names carry a generated suffix
   (`observe-continuation-read-<3 chars>`), so task records must be matched
   by the frozen task-name prefix. The implemented reader uses exactly this
   path: two name-scoped reads with explicit sort and limit, plus nothing
   else; a second read is byte-identical (reads mutate nothing).
4. **Identity and failure details survive the process boundary.** B read
   A's exact stable flow-run ids, the retained generated run names, both
   terminal states, and the safe failure surfaces: the persisted FAILED
   flow-run state message is `Flow run encountered an exception:
   RuntimeError: <fixed fixture text>` and the task-run state message
   carries the same class and text. A cold empty store reads back empty —
   history is never fabricated.
5. **Parameter redaction boundary (measured limitation).** The local store
   persists flow-run `parameters` including the serialized injected port
   object, private attributes included: through the supported client API,
   process B could read the synthetic secret marker back from the raising
   port's run (and only that run). No Prefect surface redacts it. The 05B
   reader surface therefore exposes run identity and state text only — no
   parameters, no result payload — and the tests assert the marker absent
   from every reader-visible surface and both children's captured output.
   This boundary is the reason the record type is frozen to
   identity-plus-state fields by a static test.
6. **Isolation and separation.** Hostile `PREFECT_API_URL` /
   `PREFECT_API_DATABASE_CONNECTION_URL` / foreign home / non-loopback host /
   fixed port injected into process B's own environment, plus a hostile
   `.env` in its starting working directory, did not survive B's own
   scrub/pin/isolated-cwd protocol: B resolved `PREFECT_API_URL=None` and
   the explicit-root database, and every socket destination stayed
   loopback. The Prefect-level read path needs no repository code at all
   (the standalone probe's reader imported none); the shipped reader lives
   in the frozen POC adapter, and children opened no repository file beyond
   the adapter source (see post-review revision 1 below for the tightened
   exact-source-file load), never wrote repository state, and never touched
   `data/`.

**Post-review revisions (Codex exact-head adversarial review).** Five
required findings were implemented before any review PASS; each tightened a
boundary the probe had left wider than this ADR freezes:

1. **Credential-read boundary in the child probe.** The child processes no
   longer import the `trader` package at all: `trader/__init__.py` searches
   for and parses the repo-root `.env.local` — all of its key/value
   contents, not only proxy values — at import time, so
   `from trader.runtime import sidecar_prefect_poc` added exactly that
   read. The children now load the adapter module from its exact source
   file via `importlib.util.spec_from_file_location`, which executes no
   package initializer; a static test pins the child source to zero
   `trader` imports, the repository-open audit rejects `.env.local`
   explicitly, and the permitted repository reads stay exactly the three
   adapter source files (plus stale bytecode beside them). No actual
   `.env.local` was inspected, read, or created while implementing or
   verifying this.
2. **Frozen flow scope.** `read_local_terminal_history()` takes no
   argument: the query is bound to `POC_FLOW_NAME` (the `like_` filter
   references the frozen constant directly), so no caller can point the
   reader at any other named flow's retained history in the local store.
   A static test proves the reader signature is empty and the filter is
   the constant.
3. **Terminal-only contract.** Records are filtered through the
   explicitly frozen `POC_TERMINAL_STATE_TYPES = frozenset({"COMPLETED",
   "FAILED"})` — exactly the two terminal state types this
   characterization observed; every other Prefect state type (including
   CANCELLED/CRASHED, uncharacterized here) is excluded. The writer child
   now also persists one deliberately nonterminal SCHEDULED flow run of
   the POC flow (created, never executed — the shape a crashed process
   leaves behind), and both children's reads exclude it: the test asserts
   its id and `SCHEDULED` state were persisted yet appear in no terminal
   history, in either process.
4. **Repeatable nonmutation proof.** The two-process test captures
   read-only sqlite counts (`flow`, `flow_run`, `task_run`) under the
   temporary Prefect DB path through a `file:///...?mode=ro` URI after
   the writer exits and before the reader starts, captures them again
   after the reader exits, and asserts them equal — measured:
   `flow=1, flow_run=3, task_run=2` (two terminal runs plus the
   deliberately nonterminal run; it created no task run), unchanged by
   the reader's two reads. The read-only count is derived from the
   temporary state root alone and never touches the repository or
   production `data/`.
5. **Pre-launch physical store separation.** The two-process test now
   asserts, before either child launches, that the resolved explicit
   runtime state root lies inside `Path(tempfile.gettempdir()).resolve()`
   and outside `PROJECT_ROOT.resolve()` (both sides resolved, so a
   Windows 8.3 short-name spelling of the temp directory cannot make
   the comparison lie). The check is path-only: it also proves the
   root disjoint from the repo `data/` tree and the domain DB without
   enumerating, statting, or opening anything inside them — no `data/`
   path is ever named by the check, keeping the ADR's no-`data/`-access
   exclusion intact while the separation is asserted directly instead
   of only inferred from absent repo-tree differences after cleanup.

**Disposition.** Consumed exactly as the decision section allows:
fixture/local Prefect flow/task terminal history is readable after process
exit from one isolated, explicitly located Prefect-owned runtime state
root, with success/failure and safe failure details operationally
observable while fixture domain state stays unchanged. No CI change was
needed: the focused POC job already selects
`tests/test_v3_sidecar_prefect_poc.py` in its per-run pinned venv, and the
full suite (without the extra) skips the Prefect-dependent tests
unchanged. Everything in "Still unconsumed" above stays unconsumed.
