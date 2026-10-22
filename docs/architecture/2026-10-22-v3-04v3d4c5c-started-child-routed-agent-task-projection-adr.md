# V3-04V3d4c5c read-only STARTED-child RoutedAgentTask projection

- Status: **FROZEN CODEX ADR — implementation authorized within this boundary**
- Date: 2026-10-22
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `651a9a792d416d084155506d6c85aaf9abea68b4` (PR #450)
- Feasibility history: [c5a STOP finding](2026-10-21-v3-04v3d4c5a-source-bound-agent-task-projection-adr.md), retained unchanged
- Prerequisite: [c5b source-bound task-binding evidence](2026-10-21-v3-04v3d4c5b-task-binding-evidence-adr.md)
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete file/code implementation and revisions: operator-configured local Claude Code CLI

## Decision

The c5a feasibility stop remains historically correct: before c5b, persisted child evidence could not reconstruct the original AgentTask inputs. c5b now durably binds the exact original `subject_id`, ordered `input_refs`, `decision_cutoff`, `invocation_id`, `code_revision`, all other task-spec business values, route identity, and the unchanged `task_spec_sha256`. It verifies this evidence through the existing publication and registration lineage. This c5c slice consumes that evidence to project exactly one registered child whose genuine, complete V3-02 event chain currently ends at `RUNNING` (the child `STARTED` state).

The projection is pure typed data. It returns one real `RoutedAgentTask`, minted by the existing V3-04V2a `route_agent_task` factory, plus a fixed redacted proof summary. It accepts no caller-supplied AgentTask, route identity, business input, policy, route snapshot, backend, model, profile, fallback, tools, schema, prompt, or provenance override. In particular, it never synthesizes a cutoff, refs, invocation id, or code revision. All original business values come from c5b evidence re-proved against genuine sources.

Judge A and Judge B are both supported. The source-derived role, route id, and route fingerprint must resolve one-to-one to the exact currently approved V2a route and the corresponding fixed judge role. Any mismatch, ambiguity, stale identity, unsupported route or evidence gap fails closed with no projected task.

## Authorized read proof

For one exact `child_job_id`, the request must carry the exact genuine c4c2 `SidecarSpawnCompletionResult` and exact current d4c1 `SidecarChildEnvelopePolicyResult` source values that the existing projection/proof contracts can revalidate, plus an already-open isolated V3 store and explicit initialized isolated child-input root. The source values are proof inputs, not caller overrides: their existing private capability/derivation checks must run before any persistence read, and no caller-created/copied equivalent is accepted. Compose the existing strict proof paths without changing their meanings, in this order or an equivalent fail-closed order:

1. Prove the genuine original/reconciled PREPARE source and exact current d4c1 policy derivation; reconstruct the complete canonical d4c2 registration batch and all d3b bindings.
2. Verify the d4b2b2b committed publication for every unit in that batch against the explicit child-input root, including source-derived canonical bytes and durable commit evidence.
3. Verify the d4c5b original task-binding evidence and exact downstream association through the selected unit, publication, and registered child. The selected binding must identify the same source unit, work item, judge role, task id, route id/fingerprint, blind-packet identity/digest, and unchanged task-spec digest. Use the original ordered refs and original times/provenance only.
4. Prove the complete persisted d4c2 child registration and d4c4 `SCHEDULED → CLAIMED → STARTED` event chain anchored at the immutable registered snapshot. The requested child must occur exactly once in the complete batch, have one exact current projection, and currently be `RUNNING`. A stale START receipt or status field without the full anchor is insufficient.
5. Match the exact source-bound route id and fingerprint to exactly one active current V2a Judge A or Judge B identity and route snapshot. Prove its role agreement through genuine PREPARE/task-binding lineage and the same published child input. Reconstruct `AgentTaskBusinessInputs` exclusively from the verified c5b evidence, then call the existing central `route_agent_task` once to mint the result.

If any required value or association cannot be independently proven from these existing sources and readers, stop and report the smallest missing read-only proof boundary to Codex. Do not alter a predecessor contract, infer a value from timestamps/naming, accept caller replacement values, or continue with partial proof.

## Result and behavior

Return exactly one validated `RoutedAgentTask` carrying the genuine central factory capability and complete immutable current V2a snapshot. The companion projection result contains only fixed, redacted observations sufficient to identify the selected child and the verified source/batch/publication/binding/anchored-chain proof. `repr` and all errors are fixed and secret-safe; do not include raw packet contents, task refs if considered sensitive, source payloads, profiles, tokens, or exception text.

The operation performs no writes, filesystem publication, checkpoint append, claim/lease mutation, schedule/due selection, fairness/admission decision, backend/provider/runtime call, Agent invocation, result/output/acceptance handling, retry, child completion, parent sequence advancement, or GREEN decision. It returns no `AgentResult`, output bytes, acceptance receipt, publication, request, runtime handle, or effect claim. Production composition and behavior remain unchanged.

## Module and safety boundaries

Allowed: a narrow isolated application read request/result/entrypoint; minimal private proof composition or read-only store plumbing required to compose the existing c4/d4/c5b proofs; focused hermetic tests and fresh-process import/scope guards; this ADR and factual review/semantic-ledger updates.

Forbidden: schema/migration or persistence writes; changes to V3-02 transitions or d3b/d4b/d4c/c5b proof semantics; any duplicate route registry/factory or caller override; any Agent/backend/provider/runtime or external I/O; output/result/acceptance/publication; scheduling, fairness, lease, retry, completion, parent sequence 5+, Product Control, Prefect, CLI/UI/cron; V2/live DB/`data/`; strategy, research, risk, approval, or trading behavior. Never inspect or modify `data/` or `data/trader.db`.

Keep `trader.application` lazy. The new import graph may depend only on pure Agent contracts/routing, existing source/evidence derivation and validation, and explicitly isolated read-only V3 persistence/proof APIs plus standard library. It must not import runtime/backend, Product Control, scheduler, V2/live, CLI/UI, strategy, risk, approval, or trading modules. No production call site is authorized.

## Acceptance criteria

1. The API takes only the exact genuine c4c2 completion, exact current d4c1 policy result, already-open isolated store, explicit isolated root, and one child id. It rejects wrong types, lookalikes, incomplete/stale sources, wrong store/root ownership, and any extra caller-authored task/business/route values or override arguments.
2. Every unit's canonical registration, binding, committed publication, and c5b evidence is proved before returning any task. Any missing, duplicate, partial, reordered, copied, stale, corrupt, cross-wired, or mismatched batch member makes the operation return no routed task.
3. Only a uniquely registered child with a complete immutable registration anchor and valid full `SCHEDULED → CLAIMED → STARTED` chain whose current status is exactly `RUNNING` is eligible. Unstarted, terminal/later, duplicated, absent, corrupt, or status-only children fail closed.
4. Both Judge A and Judge B paths have positive isolated coverage. For each, exact source role, task type, route id, route fingerprint, factory snapshot, task business fields, ordered input refs, original cutoff, invocation id, code revision, and recomputed original task-spec digest agree. Cross-role route substitution, stale/unknown/current-route mismatch, duplicate route match, or any caller-derived value is rejected.
5. The returned value is exactly one genuine V2a `RoutedAgentTask` from the central factory and preserves its private capability. Proof observations and failure paths are typed, immutable, fixed, and redacted.
6. Tests prove zero writes and zero backend/provider/runtime/Agent calls, no result/output/acceptance/publication artifact, and no lifecycle or parent changes. Fresh-process import/scope guards show no forbidden dependency and preserve lazy `trader.application` imports.
7. All persistence tests use `tmp_path` isolated V3 stores and explicit temporary child-input roots; no test may touch `data/` or the live trader DB. Run focused projection and affected source/registration/publication/START/V2a routing/packaging tests, all affected V3 tests, characterization, Ruff, compile/diff/package/scope checks, and the fixture Agent eval smoke required by `.agents/skills/run-polymarket-daily/references/evals.md`. The smoke is harness evidence only, never a production trajectory claim.
8. Require exact final PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` all green. Codex performs the adversarial exact-head review and explicitly records PASS; concrete findings return to the same Claude Code session for revisions. No implementer self-approval.
9. Merge only to `v3` after review PASS and required CI green. Then update #143/#181 with consumed and still-unconsumed boundaries, fast-forward the clean primary checkout, and safely clean the feature branch/worktree without touching live data.

## Semantic boundary

This consumes only read-only projection of one exact currently STARTED registered daily-review child into inert typed V2a-routed task data. Backend binding/invocation, provider/runtime, results/output validation or acceptance, publication, retries/errors, due selection/scheduling/fairness, lease renewal/reclaim, child completion/sequence 5+, parent completion, global completeness/GREEN, Product Control/Prefect/runtime/UI/cron, V3-10, and every V2/live/trading authority remain separately gated.
