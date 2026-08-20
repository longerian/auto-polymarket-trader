> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# T-2 Recheck and Guarded Batch Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an auditable Codex T-2 research pass and an explicitly invoked, fail-closed batch execution command that consumes only the fresh T-2 plan.

**Architecture:** Extend the existing daily run artifacts with a second prepare/finalize phase. T-2 preparation is public-only, finalization performs deterministic strategy rebuilding and read-only preflight, and batch execution delegates every order to the existing per-strategy execution service.

**Tech Stack:** Python 3.14, Pydantic 2, pathlib JSON/Markdown artifacts, pytest, existing SQLite storage and execution service.

## Global Constraints

- T-2 means a configurable window ending before the saved 90-minute kickoff.
- T-2 preparation never accesses wallet credentials.
- T-2 finalization and preflight are read-only.
- Batch execution is possible only from a non-expired finalized T-2 plan.
- Manual mode requires `--approve`; auto mode still requires explicit command invocation.
- Stop the batch on the first failure and record the partial result.
- Never cancel a stale order automatically.

---

### Task 1: T-2 artifact models and public-only preparation

**Files:**
- Modify: `trader/daily.py`
- Modify: `trader/cli.py`
- Modify: `tests/test_daily.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Produces: `prepare_t2_run(storage, public, runs_dir, run_id, hours_before, now) -> T2PrepareResult`.
- Produces: CLI `daily-recheck-prepare --run RUN_ID --hours-before 2`.

- [ ] **Step 1: Write failing preparation tests**

Use a fake public client and a fake live client that raises if touched. Assert refreshed candidates, kickoff-window filtering, exact market mapping, `t2-candidates.json`, `t2-research-brief.md`, and `research-t2/*.json` templates.

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_daily.py tests/test_cli.py -q`

Expected: missing T-2 command/function.

- [ ] **Step 3: Implement atomic public-only artifact generation**

Validate the original run id/path, load `candidates.json`, refresh each market, and write deterministic T-2 files without constructing or calling the live gateway.

- [ ] **Step 4: Pass tests and commit**

Run: `pytest tests/test_daily.py tests/test_cli.py -q`

Expected: all focused tests pass.

Commit: `feat: prepare public-only t2 research runs`

### Task 2: T-2 research finalization and fresh strategy plan

**Files:**
- Modify: `trader/daily.py`
- Modify: `trader/storage.py`
- Modify: `trader/cli.py`
- Modify: `tests/test_daily.py`
- Modify: `tests/test_storage.py`

**Interfaces:**
- Produces: `finalize_t2_run(storage, config, runs_dir, run_id, now, preflight_strategy) -> T2FinalizeResult`.
- Produces: CLI `daily-recheck-finalize --run RUN_ID`.

- [ ] **Step 1: Write failing finalization tests**

Cover missing/invalid research, stale prices, strategy ids containing the T-2 phase, conservative recommendation, no-trade blockers, superseded T-24 selection state, and an open stale order blocker with no cancellation call.

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_daily.py tests/test_storage.py tests/test_cli.py -q`

Expected: no T-2 finalizer or selection-state method.

- [ ] **Step 3: Implement strict validation, persistence, and read-only preflight**

Persist research phase `T2`, generate new strategies with ids `daily-<run>-<candidate>-t2-<mode>`, retain earlier records, and write `t2-strategy-plan.json` plus Markdown.

- [ ] **Step 4: Pass tests and commit**

Run: `pytest tests/test_daily.py tests/test_storage.py tests/test_cli.py -q`

Expected: all focused tests pass.

Commit: `feat: finalize fresh t2 strategy plans`

### Task 3: Guarded batch execution service

**Files:**
- Create: `trader/batch.py`
- Modify: `trader/cli.py`
- Create: `tests/test_batch.py`
- Modify: `tests/test_cli.py`

**Interfaces:**
- Produces: `execute_t2_plan(run_dir, approved, execution_mode, now, execute_strategy) -> BatchExecutionSummary`.
- Produces: CLI `daily-execute --run RUN_ID [--approve]`.

- [ ] **Step 1: Write failing batch gate tests**

Cover missing plan, expired plan, T-24 plan rejection, non-recommended rows, manual approval, auto explicit invocation, stale-order blocker, fresh preflight rejection, sequential success, first-failure stop, and atomic result artifact.

```python
summary = execute_t2_plan(...)
assert summary.submitted == ("strategy-1",)
assert summary.failed_strategy_id == "strategy-2"
assert execute_calls == ["strategy-1", "strategy-2"]
```

- [ ] **Step 2: Confirm failures**

Run: `pytest tests/test_batch.py tests/test_cli.py -q`

Expected: missing batch service/command.

- [ ] **Step 3: Implement parsing and delegated execution**

Validate the artifact schema and phase/timestamps before any call. Call `ExecutionService.execute` sequentially so every strategy receives a fresh existing preflight. Persist `t2-execution-result.json` after each attempted strategy.

- [ ] **Step 4: Pass tests and commit**

Run: `pytest tests/test_batch.py tests/test_cli.py -q`

Expected: all focused tests pass and no fake cancel call occurs.

Commit: `feat: add guarded t2 batch execution`

### Task 4: End-to-end command workflow and documentation

**Files:**
- Modify: `tests/test_end_to_end.py`
- Modify: `README.md`

**Interfaces:**
- Verifies: T-24 prepare/finalize -> T-2 prepare/finalize -> guarded fake execution -> sync -> settle -> report.

- [ ] **Step 1: Write a failing fake-gateway end-to-end test**

Build one match through the full artifact lifecycle. Assert one exact strategy id is submitted, repeated sync is idempotent, settlement produces one cash result plus all decision evaluations, and report totals remain separate.

- [ ] **Step 2: Confirm the end-to-end failure**

Run: `pytest tests/test_end_to_end.py -q`

Expected: missing integration wiring or output mismatch.

- [ ] **Step 3: Add only the wiring/documentation required by the test**

Document the exact PowerShell command sequence and prominently state that `daily-execute` can spend real funds in live mode while all preceding commands are public/read-only except credentialed preflight.

- [ ] **Step 4: Run focused and full verification, then commit**

Run: `pytest tests/test_daily.py tests/test_batch.py tests/test_end_to_end.py tests/test_cli.py -q`

Run: `pytest -q`

Expected: all tests pass.

Commit: `docs: complete t2 trading workflow`
