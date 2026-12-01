# V3-06Q: Prefect STARTED-child routed task projection characterization

- Date: 2026-12-01
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base v3 SHA: 4c87f803eee0a494b6c1ade05ba1a7f89e812c13
- Scope: fixture-only extension of the single combined 06N/06O/06P Prefect lifecycle
- Production disposition: none; the c5c projection entry, the c5b evidence publication service, the c5b lineage verifier, and every predecessor contract remain unchanged

## Decision

Continue the existing one-cycle loopback Prefect scenario unchanged: the genuine sequence-4 C4A/B/C/C4C2 completion and exact replay, two source-bound published child inputs, the D4C2 atomic registration and exact replay, and the one fixed-ordinal child claimed and STARTED through D4C3/D4C4 are reused exactly as V3-06N/06O/06P committed them.

One synthetic-input-only V3-06Q branch joins that exact run. Because the scenario's prepare manifest is committed by the executor's pre-schedule seed through the manifest-only c2b persistence service, and the d4c5b repository contract never backfills a legacy manifest-only row, the seed's single first acceptance for this one mode now goes through the existing real `SidecarPrepareEvidencePublicationService.publish_prepare_with_task_binding_evidence` over the same genuine producer/assembler result: the manifest row is byte-identical (the same unchanged C1 fences and columns) and the result's own captured c5b task-binding evidence batch commits atomically in the same transaction. No other mode changes, nothing is inferred, and no proof is substituted.

Inside the flow task, after the START replay, the branch re-proves the c5b lineage read-only through the existing `verify_sidecar_prepare_task_binding_evidence_lineage` over the same open store and the same initialized private publication root, then calls the unchanged `project_started_sidecar_child_routed_agent_task` exactly twice:

- with the exact genuine in-memory completion, its exact durable parent `DomainJob`, the exact d4c1-derived policy result of this run, the isolated open store, the explicit initialized root, and the selected fixed ordinal's explicit child job id. The result must be exactly one `SidecarStartedChildRoutedAgentTaskProjection` carrying exactly one central-factory `RoutedAgentTask` whose snapshot equals the current `derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY)` and whose task reproduces the verified evidence task field-for-field — task id, subject, ordered input refs with digests, created/cutoff/deadline window, invocation id, code revision, policy-owned task type, and the recomputed original task-spec digest — with the evidence role, route id, and route fingerprint equal to the current Judge A identity. Every value stays inside the task process.
- with the still-SCHEDULED sibling's explicit child job id through the same seam, proving the one fixed typed value-free `SidecarChildRoutedTaskProjectionRejection` (the fixed not-RUNNING text, suppressed chaining) and zero writes.

Both calls are bracketed by identical read-only state snapshots — full row contents and counts for the isolated jobs, transition-event, child-binding, checkpoint, and C5B evidence tables; the full occurrence (its four-checkpoint prefix and parent job); and both child jobs. These values stay inside the task process. Equal snapshots prove no count-preserving row rewrite, job, event, binding, checkpoint, sequence-5, or evidence write, and no parent progression. The branch performs no Agent, backend, provider, runtime, or collect call, dispatches no intent, authorizes nothing, accepts no result, associates no output, completes no child, and appends no sequence-5 row; application invocation occurs only from this fixture branch and no second lifecycle exists.

## Prefect result and independent read

The Prefect result gains exactly two fixed classifications — `projected` and `rejected` — appended to the existing fifteen-field safe tuple of the combined mode; the two synthetic child ids remain the only identifiers. No RoutedAgentTask, proof, token, path, task ref, route value, fingerprint, or source or routing detail crosses the result boundary.

The existing separate read-only SQLite subprocess reader keeps its embedded program delivered on stdin (`python -`) with only the store path and the two synthetic child ids in argv, opens the database `mode=ro` with `query_only`, and now also proves the complete four-checkpoint prefix (no sequence-5 append) and exactly one committed c5b evidence row, emitting only fixed counts, ordinals, classifications, and synthetic ids. The fresh post-exit V3 reader's read-only table counts additionally prove the evidence table holds exactly one row for this mode and zero for every other mode of the family, before and after its reads.

The frozen closed static import allowlists gain only precise required paths: the c5c projection entry, the c5b lineage verifier, and the central V2a routing registry join both fixture import allowlists, and the d4c5b evidence-publication module joins the audited executor repo-open allowlist. No guard is weakened; the 06A–P acceptance evidence stays intact.

## Boundaries

This is a fixture characterization only. It adds no production module and changes no c5b/c5c contract, schema, migration, repository fence, publication, registration, claim, START, scheduling, lease renewal/reclaim, retry, provider, Agent, dispatch, result, acceptance, child-completion, parent-terminality, collector, V2, live database/data, cron, strategy, research, risk, approval, or trading behavior. It reads no credential, opens no repository data path, and creates no second full loopback Prefect lifecycle.

## Implementation and review

- Initial implementation author: Claude Code (GLM), from the isolated feature branch `codex/v3-06q-prefect-routed-task-projection` at the exact base above
- Quota fallback: Claude Code returned HTTP 429 with an explicit five-hour limit and its writer process stopped. Codex then corrected the Ruff import findings and the fixture's lowercase SHA-256 validity predicate; no production code changed.
- Changed paths: `tests/fixtures/v3_06a_typed_sidecar_port_fixture.py`, `tests/test_v3_sidecar_prefect_poc.py`, and this ADR; nothing else
- Independent Codex review: the first review of commit `a8a1c8289519dfb3c02d4687ba28a249d789b5e3` found a P2 gap because count-preserving row edits were not covered by the zero-write snapshots. The fixture now snapshots the full synthetic `jobs`, transition-event, child-binding, checkpoint, and C5B evidence rows in-process around both calls. Independent review of commit `803fff8bde21008c1b459ef1e39a123c189d8e5d`: **PASS, no remaining findings**; exact submission-head review will be repeated after the acceptance update.
- Exact-head CI on `33bff57988898f560859146f6c3d4257c27915de`: `v3-characterization` passed; `focused-tests` and `full-suite` each found the same static guard failure because the new seed used the broad `trader.application` package import. The executor now loads only the exact evidence-publication module and the AST guard counts literal `importlib.import_module` paths in its exact import set. Re-run all three Linux jobs on the corrected final head; merge remains gated on all passing.

## Validation

Validation used a new Linux Python 3.12 environment at `/home/administrator/.cache/v3-06q-venv`, outside the checkout, with the CI Prefect extra (`prefect==3.8.8`, `sqlalchemy==2.0.44`, `pydocket==0.27.1`). From `/mnt/d/Dev/cache/temp/codex-v3-06q-prefect-routed-task-projection`:

- `python -m py_compile tests/fixtures/v3_06a_typed_sidecar_port_fixture.py tests/test_v3_sidecar_prefect_poc.py` — passed.
- `ruff check tests/fixtures/v3_06a_typed_sidecar_port_fixture.py tests/test_v3_sidecar_prefect_poc.py` — passed.
- `git diff --check` — passed.
- Original focused pytest selection covering the C5B evidence suite, C5C binding and dispatch/projection suites, the original 06N/O/P Prefect lifecycle, and frozen import-boundary guards — **72 passed in 78.63s** before the CI correction.
- After the CI correction: the child-program import guard passed; the combined focused characterization selection passed **4 tests in 59.54s**. Ruff, `py_compile`, and `git diff --check` passed. The combined Prefect scenario runs its strict SQLite reader through the existing stdin subprocess path.

No local full-suite run was attempted. Exact-head Linux CI remains required: `focused-tests`, `v3-characterization`, and `full-suite` must all pass on the corrected PR head before merge.
