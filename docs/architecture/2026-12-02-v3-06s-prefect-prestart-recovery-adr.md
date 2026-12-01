# V3-06S: Prefect pre-START child recovery characterization

- Date: 2026-12-02
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base v3 SHA: 0977b71a44a981405f36ad239fcca38c96fc93a7
- Scope: fixture-only extension of the single combined
  06N/06O/06P/06Q/06R Prefect lifecycle
- Production disposition: none; the unchanged D4C3 claim entry, the
  frozen D4C7B entry `reclaim_sidecar_child_job`, the frozen D4C7C entry
  `expire_sidecar_child_job`, their ADRs
  (`2026-10-21-v3-04v3d4c3-exact-child-claim-adr.md`,
  `2026-10-23-v3-04v3d4c7b-prestart-claimed-child-reclaim-adr.md`,
  `2026-10-23-v3-04v3d4c7c-expire-never-started-child-adr.md`), and every
  predecessor contract remain unchanged

## Decision

Continue the existing one-cycle loopback Prefect scenario unchanged: the
genuine sequence-4 C4A/B/C/C4C2 completion and exact replay, both
source-bound published child inputs, the D4C2 atomic registration and
exact replay, the one fixed-ordinal child claimed and STARTED through
D4C3/D4C4 with both exact replays, the C5B lineage re-proof, the C5C
STARTED-child projection with its scheduled-sibling rejection, and the
read-only C5D1 dispatch-intent boundary proof are reused exactly as
V3-06N/06O/06P/06Q/06R committed them. No second lifecycle, no second
Prefect startup, and no additional flow, task, schedule, or deployment
exists.

One synthetic-input-only V3-06S branch joins that exact run, inside the
same task process, after the successful C5D1 proof and its zero-write
re-proof. The branch first validates the authentic prefix and the
original sibling state against the run's own existing baseline: the
selected child is still the exact leased RUNNING job the 06P START
committed, the second fixed ordinal is still byte-identical to its exact
registered initial SCHEDULED snapshot with zero transition events, and
the occurrence still carries exactly its four-checkpoint prefix. The
branch then spends only that other fixed ordinal — the one registered
child the 06P claim/START never touched — through the existing public
seams with explicit fixed synthetic UTC instants only:

1. **D4C3 claim.** Exactly one initial claim of the already registered
   still-SCHEDULED sibling through the same unchanged public entry with
   an explicit fixed synthetic UTC claim time (half the child's own
   schedule span), a fixed synthetic owner, a fixed synthetic claim
   token, a lease ending one eighth of the span later, and
   `expected_attempt_count=0`; then the exact same-request replay. The
   proof pins the fixed output (prior `scheduled` → result `claimed`,
   attempt 0 → 1, the exact requested lease), and the complete-row
   bracket proves the selected RUNNING child, both immutable
   registration bindings, both publication/source rows, the parent, and
   the sequence-4 checkpoint prefix are unchanged except for the one
   named child's jobs row and its exactly one appended event.
2. **D4C7B reclaim at old-lease-expiry equality.** With the durable
   anchored event chain proving the named child's complete history is
   exactly the one claim — no START anywhere — one reclaim command whose
   occurrence time equals the persisted lease expiry (the first
   reclaimable moment of the unchanged kernel) installs a legal rotated
   token and fresh lease ending at three quarters of the span with the
   same logical owner and `expected_attempt_count=1`; then the exact
   same-request replay. The proof pins the fixed result, the attempt
   incrementing exactly once (1 → 2), `CLAIMED` staying `CLAIMED`, the
   lease triple rotating to exactly the requested values with
   `started_at` still absent, and the same isolation bracket. One
   preceding zero-write boundary rejection exercises the exact legal
   boundary one microsecond strictly before the lease expiry: the
   unchanged kernel's fixed value-free rejection, with no token in any
   rendered text and a complete-row equality bracket proving zero
   writes.
3. **D4C7C expire at hard-deadline equality.** On that same
   still-never-STARTed CLAIMED child, one three-field expire command at
   exact `deadline_at` equality (the first expirable moment) — then the
   exact same-request replay. The proof pins the fixed
   `DEADLINE_EXPIRED + TASK` result, the unchanged attempt counter
   (2 → 2), the cleared lease triple, `completed_at` at the command
   time, no runtime/output reference, and the same isolation bracket.
   One preceding zero-write boundary rejection exercises the exact legal
   boundary one microsecond strictly before the hard deadline with the
   fixed value-free before-deadline outcome and a zero-write bracket.

The branch closes by proving the persistent event sequence and order of
the whole recovery — exactly claim, reclaim, expire, never a START, with
the final projection exactly the expire receipt's job — while the
selected RUNNING child, the occurrence's four-checkpoint prefix (no
sequence-5 row), both registration bindings, and every port/provider
counter compare equal to the branch's entry baseline. The V3-06R
zero-write proof and its no-dispatch-intent assertion are retained
unchanged before this branch.

This characterizes the existing seams over synthetic durable events
inside one live task process. No relevant process is terminated or
restarted, so no process restart, Prefect recovery or scheduling, or
production fault recovery is performed or claimed; the synthetic scene
stands in for the durable-aftermath half of a restart, and the seams'
own strict reloads re-prove the scene inside every transaction.

## Exact proof and no-write evidence

Every step is bracketed by the branch's complete-row snapshot contract,
reusing the existing `_projection_state` helper: full row contents —
not only counts — for the isolated `jobs`,
`job_transition_events`, `daily_review_sidecar_child_job_bindings`,
`daily_review_sidecar_checkpoints`, and C5B
`daily_review_sidecar_prepare_task_binding_evidence` tables, plus the
table counts, the full occurrence, and both child jobs. The isolation
comparison proves the occurrence, the selected RUNNING child, both
binding tables' rows, the checkpoint chain, and the evidence rows
compare equal; in the `jobs` table exactly the named child's row
changed; and the whole-row event table is the exact prior prefix plus
exactly the permitted number of appended rows — precisely one for each
fresh transition, three across the whole branch — each proven to belong
to the named child, with the `job_id` column position derived from the
live table definition through SQLite's own `PRAGMA table_info`
introspection rather than a hardcoded ordinal, and the count tuple
incrementing exactly that once in its event member alone. The two
rejection steps prove the exact state compares fully equal before and
after (zero writes). The claim, reclaim, and expire replays are each
bracketed by a complete-row snapshot taken immediately before and
re-read immediately after the replay call, compared for exact equality
in addition to the receipt/result and durable-job checks, so no
count-preserving row rewrite can survive any replay. The existing
post-branch publication readback keeps asserting the unchanged
prefix-4 checkpoint record, parent facts, and bounded port/provider
totals.

## Safe Prefect result and subprocess boundaries

The Prefect result gains exactly eight fixed classifications appended to
the combined mode's safe tuple (`claimed`, `exact_replay`, `rejected`,
`reclaimed`, `exact_replay`, `rejected`, `expired`, `exact_replay` —
the pre-START recovery sequence); the two synthetic child ids remain
the only identifiers. No claim or reclaim token, lease instant, receipt,
command, event payload, fingerprint, path, or raw row crosses the
Prefect result boundary; the full proof stays inside the task process.

The executor's bounded decode validates the fixed twenty-six-field shape
(all strings except the preselected integer ordinal) and the fixed
classifications before exposing the observation keys; every other mode
of the family never sees the keys. The existing separate read-only
SQLite subprocess reader keeps its embedded program delivered on stdin
(`python -`) with query-only access; its ordinal-1 claim/START checks
and ordered binding proofs are unchanged, and its sibling section now
re-proves the durable claim/reclaim/expire chain cross-process — exact
command keys, statuses, attempt counters (0 → 1 → 2 → 2), the rotated
token inequality, the old-lease-expiry reclaim equality, the
hard-deadline expire equality, the fixed `deadline_expired + task`
classification, the cleared lease triple, and the contiguous
prior/result chain — with the fixed counts now `[3, 7, 2, 4, 1]`.

The frozen closed static import allowlists gain only the four exact
required paths: `trader.application.sidecar_child_reclaim`,
`trader.persistence.sidecar_child_reclaim_store`,
`trader.application.sidecar_child_expire`, and
`trader.persistence.sidecar_child_expire_store` (branch-local, inside
the combined child-registration branch only). The D4C3 claim module was
already allowlisted by V3-06P and is reused unchanged; the
`trader.jobs` and `trader.persistence.errors` paths were already
allowlisted. No guard is weakened; the 06A–R acceptance evidence and the
exact closed allowlist shapes stay intact.

## Boundaries

This is a fixture characterization only (FIXTURE; no production
semantics). It adds no production module and changes no D4C3/D4C7B/
D4C7C/V3-02 kernel, schema, migration, repository fence, registration,
publication, claim, START, lease, due-selection, scheduling, retry,
provider, transport, runtime, Agent, backend, dispatch, result,
acceptance, child-completion, parent-terminality, collector, D2
trusted-source decision, V2, live database/data, cron, strategy,
research, risk, approval, or trading behavior. It reads no credential,
opens no repository data path, performs no provider/transport/runtime
call, simulates no authorization, and creates no second full loopback
Prefect lifecycle.

## Implementation and review

- Initial implementation author: Claude Code (GLM), from the working
  tree at the exact base above on
  `codex/v3-06s-prefect-prestart-recovery`
- Changed paths: `tests/fixtures/v3_06a_typed_sidecar_port_fixture.py`,
  `tests/test_v3_sidecar_prefect_poc.py`, and this ADR; nothing else
- Independent Codex review: **PENDING** — Codex owns boundaries and
  acceptance and will independently review the isolated working-tree
  diff; no self-approval is claimed
- Exact-head CI: **PENDING** — Codex to run and record `focused-tests`,
  `v3-characterization`, and `full-suite` on the reviewed head; merge
  remains gated on all passing and on Codex review PASS

## Validation

Local validation used the isolated Linux CI distribution (Python 3.12.3)
and a fresh task-specific virtual environment with the CI `dev` and
`v3-prefect-poc` extras. The Linux process working directory was the
independent remote-v3 clone at
`/mnt/d/Dev/cache/temp/codex-v3-06s-prefect-prestart-recovery`; the source
mount was read-only, so bytecode output was directed to a task-specific
`/tmp` directory and pytest's cache provider was disabled.

- `pytest -q -p no:cacheprovider -rs` over
  `tests/test_v3_sidecar_child_reclaim.py`,
  `tests/test_v3_sidecar_child_expire.py`, the combined
  `test_v3_06n_06o_06p_prefect_claims_and_starts_one_registered_child`,
  both frozen fixture import/scope guards, and the embedded child-program
  honesty/stdin guards — **136 passed, 2 skipped in 197.08 seconds**.
  The two skips are the explicitly platform-scoped Windows durability
  refusal tests in the reclaim and expire contract suites. The combined
  Linux Prefect lifecycle, including its embedded reader subprocess,
  passed.
- `py_compile` for the fixture, Prefect test module, and both reclaim/expire
  contract test modules, with bytecode directed to `/tmp` — passed.
- Ruff on those four Python files — passed.
- `git diff --cached --check` — passed.

Exact-head Linux CI remains required before merge:
`focused-tests`, `v3-characterization`, and `full-suite` must all pass on
the same independently reviewed final commit SHA.
