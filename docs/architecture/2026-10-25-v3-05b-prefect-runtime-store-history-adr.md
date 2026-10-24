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
