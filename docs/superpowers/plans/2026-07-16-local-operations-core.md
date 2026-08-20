> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Local Operations Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the conversational, resumable, audited operations core that Codex can drive interactively or through a six-hour read-only scheduled task without weakening any live-trading gate.

**Architecture:** Add an additive SQLite operations schema, a focused `OperationsStorage`, a deterministic `DailyOperationsService`, approval fingerprints, and recovery diagnostics around the existing daily/reconciliation/execution services. A repository skill becomes the user-facing workflow; Codex Scheduled invokes the same skill in background-read-only mode and creates match-specific T-2 one-shot checks.

**Tech Stack:** Python 3.12, SQLite, Pydantic 2, pytest, existing Polymarket clients, Codex repository skills, Codex Scheduled Tasks.

## Global Constraints

- Scope remains verified 90-minute football home/draw/away markets only.
- Position sizing remains the existing fixed-loss-cap policy; do not add Kelly sizing.
- The six-hour scheduled path may perform remote reads and local project writes only; it must have no submit, cancel, replace, close, or repricing path.
- Only the exact phrase `批准当前策略` or exact English phrase `approve the current strategy` can authorize one displayed strategy snapshot.
- Any market, account, research, strategy, price, size, fee, funder, signature type, or preflight change invalidates approval.
- Missing/stale T-2 research, unknown remote order state, geography restriction, account mismatch, fee uncertainty, minimum-size failure, stale price, or exhausted risk fails closed.
- Automatic recovery may repair derived local state only; every remote mutation requires a new explicit approval.
- Decimal values remain strings at database/JSON boundaries and `Decimal` in calculations; timestamps are stored in UTC.
- Actual cash P&L and non-cash decision evaluation remain separate ledgers.
- No test or verification step may submit, cancel, replace, or close a real order.

---

## File and interface map

**Create**

- `trader/operations_models.py`: workflow, diagnostic, automation, approval enums and immutable value objects.
- `trader/operations_storage.py`: transactional persistence for the new operations tables.
- `trader/diagnostics.py`: diagnostic creation/resolution and audited local-only repair rules.
- `trader/operations.py`: resumable workflow orchestration and machine-readable results.
- `trader/approvals.py`: canonical approval snapshot/fingerprint and exact-phrase execution gate.
- `trader/automation.py`: six-hour/T-2 scheduling directives and background-read-only policy.
- `.agents/skills/run-polymarket-daily/SKILL.md`: conversational workflow entry.
- `.agents/skills/run-polymarket-daily/agents/openai.yaml`: skill UI metadata.
- `.agents/skills/run-polymarket-daily/references/workflow.md`: command/state routing.
- `.agents/skills/run-polymarket-daily/references/research-schema.md`: existing T-24/T-2 artifact contracts.
- `.agents/skills/run-polymarket-daily/references/safety-rules.md`: approval and remote-mutation boundaries.
- `.agents/skills/run-polymarket-daily/references/automation.md`: exact recurring and one-shot prompts.
- `tests/test_operations_storage.py`, `tests/test_diagnostics.py`, `tests/test_operations.py`, `tests/test_approvals.py`, `tests/test_automation.py`, `tests/test_skill_contract.py`.

**Modify**

- `trader/schema.sql`, `trader/migrations.py`: additive schema version 2.
- `trader/storage.py`: make `unknown_remote` reserve risk and block duplicate submission.
- `trader/execution.py`: emit/resolve structured diagnostics during reconciliation.
- `trader/cli.py`: internal `daily-run`, `daily-status`, `daily-approve`, and `diagnostics` commands.
- `tests/test_storage.py`, `tests/test_reconciliation.py`, `tests/test_execution.py`, `tests/test_cli.py`, `tests/test_end_to_end.py`, `tests/test_packaging.py`.
- `README.md`, `AGENTS.md`, `.gitignore`: conversational use, scheduled behavior, generated runtime artifacts.

---

### Task 1: Operations value objects and schema migration

**Files:**
- Create: `trader/operations_models.py`
- Modify: `trader/schema.sql`
- Modify: `trader/migrations.py`
- Test: `tests/test_operations_storage.py`
- Test: `tests/test_storage.py`

**Interfaces:**
- Produces: `WorkflowSource`, `WorkflowStatus`, `WorkflowStage`, `DiagnosticSeverity`, `DiagnosticStatus`, `AutomationKind`, `ApprovalStatus`, and immutable `WorkflowRun`, `StageAttempt`, `DiagnosticRecord`, `AutomationDirective` dataclasses.
- Produces: schema version 2 tables `workflow_runs`, `workflow_stage_attempts`, `automation_runs`, `diagnostics`, `diagnostic_events`, and `execution_approvals`.

- [ ] **Step 1: Write failing enum and migration tests**

```python
def test_operations_schema_migration_is_additive_and_idempotent(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    storage.initialize()
    tables = {
        row[0]
        for row in storage.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert {
        "workflow_runs",
        "workflow_stage_attempts",
        "automation_runs",
        "diagnostics",
        "diagnostic_events",
        "execution_approvals",
    } <= tables
    assert storage.scalar("SELECT MAX(version) FROM schema_migrations") == 2


def test_workflow_stage_values_are_stable():
    assert WorkflowStage.AWAITING_T2_RESEARCH.value == "awaiting_t2_research"
    assert WorkflowStage.AWAITING_TRADE_APPROVAL.value == "awaiting_trade_approval"
    assert WorkflowStatus.BLOCKED.value == "blocked"
```

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `python -m pytest tests/test_operations_storage.py tests/test_storage.py::test_initialize_strategy_version_migration_is_idempotent -q`

Expected: FAIL because `trader.operations_models` and schema version 2 do not exist.

- [ ] **Step 3: Add the immutable operations types**

```python
class WorkflowSource(StrEnum):
    INTERACTIVE = "interactive"
    AUTOMATION = "automation"


class WorkflowStatus(StrEnum):
    ACTIVE = "active"
    WAITING = "waiting"
    BLOCKED = "blocked"
    FAILED = "failed"
    COMPLETED = "completed"


class WorkflowStage(StrEnum):
    CREATED = "created"
    SYNCING = "syncing"
    HEALTH_CHECKED = "health_checked"
    SCANNED = "scanned"
    AWAITING_T24_RESEARCH = "awaiting_t24_research"
    T24_FINALIZED = "t24_finalized"
    AWAITING_T2_WINDOW = "awaiting_t2_window"
    AWAITING_T2_RESEARCH = "awaiting_t2_research"
    T2_FINALIZED = "t2_finalized"
    PREFLIGHT_READY = "preflight_ready"
    AWAITING_TRADE_APPROVAL = "awaiting_trade_approval"
    EXECUTING = "executing"
    MONITORING = "monitoring"
    REPORTING = "reporting"
    COMPLETED = "completed"


@dataclass(frozen=True)
class AutomationDirective:
    kind: AutomationKind
    workflow_id: str
    scheduled_for: datetime
    market_id: str | None
    prompt: str
```

Define the remaining enums exactly from the approved design and use frozen dataclasses with UTC-aware `datetime` fields.

- [ ] **Step 4: Add schema version 2**

Add tables with these exact columns, checks, and keys:

```sql
CREATE TABLE IF NOT EXISTS workflow_runs (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK(source IN ('interactive','automation')),
  status TEXT NOT NULL CHECK(status IN ('active','waiting','blocked','failed','completed')),
  stage TEXT NOT NULL,
  daily_run_id TEXT,
  run_dir TEXT,
  pending_action TEXT,
  consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK(consecutive_failures >= 0),
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_stage_attempts (
  id INTEGER PRIMARY KEY,
  workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
  stage TEXT NOT NULL,
  attempt INTEGER NOT NULL CHECK(attempt > 0),
  input_fingerprint TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('running','completed','failed')),
  started_at TEXT NOT NULL,
  completed_at TEXT,
  output_json TEXT,
  error TEXT,
  UNIQUE(workflow_id, stage, attempt)
);
CREATE TABLE IF NOT EXISTS automation_runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('base','t2')),
  workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
  scope_key TEXT NOT NULL,
  scheduled_for TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  status TEXT NOT NULL CHECK(status IN ('scheduled','running','completed','failed','missed')),
  finding_json TEXT NOT NULL,
  UNIQUE(kind, workflow_id, scope_key, scheduled_for)
);
CREATE TABLE IF NOT EXISTS diagnostics (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL,
  severity TEXT NOT NULL CHECK(severity IN ('info','warning','blocker','critical')),
  scope_type TEXT NOT NULL,
  scope_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('open','resolved')),
  approval_required INTEGER NOT NULL CHECK(approval_required IN (0,1)),
  evidence_json TEXT NOT NULL,
  recommendation TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  occurrence_count INTEGER NOT NULL CHECK(occurrence_count > 0),
  resolved_at TEXT,
  UNIQUE(code, scope_type, scope_id)
);
CREATE TABLE IF NOT EXISTS diagnostic_events (
  id INTEGER PRIMARY KEY,
  diagnostic_id INTEGER NOT NULL REFERENCES diagnostics(id),
  occurred_at TEXT NOT NULL,
  event_type TEXT NOT NULL CHECK(event_type IN ('opened','repeated','repaired','resolved')),
  prior_state_json TEXT,
  evidence_json TEXT NOT NULL,
  new_state_json TEXT
);
```

Use this exact approval shape:

```sql
CREATE TABLE IF NOT EXISTS execution_approvals (
  id INTEGER PRIMARY KEY,
  workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
  strategy_id TEXT NOT NULL REFERENCES strategies(id),
  fingerprint TEXT NOT NULL,
  phrase TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('approved','invalidated','consumed')),
  approved_at TEXT NOT NULL,
  invalidated_at TEXT,
  invalidation_reason TEXT,
  order_id INTEGER REFERENCES orders(id),
  UNIQUE(workflow_id, strategy_id, fingerprint)
);
```

Set `CURRENT_SCHEMA_VERSION = 2`, preserve migration 1, and add a transactionally recorded `operations-layer` migration 2. New and legacy databases must converge on the same schema.

- [ ] **Step 5: Run focused tests**

Run: `python -m pytest tests/test_operations_storage.py tests/test_storage.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add trader/operations_models.py trader/schema.sql trader/migrations.py tests/test_operations_storage.py tests/test_storage.py
git commit -m "feat: add operations workflow schema"
```

### Task 2: Transactional operations storage

**Files:**
- Create: `trader/operations_storage.py`
- Modify: `tests/test_operations_storage.py`

**Interfaces:**
- Consumes: `Storage.transaction()` and Task 1 enums/dataclasses.
- Produces: `OperationsStorage.create_workflow()`, `load_workflow()`, `latest_active_workflow()`, `begin_stage()`, `complete_stage()`, `fail_stage()`, `upsert_diagnostic()`, `resolve_diagnostic()`, `record_automation_run()`, `save_approval()`, `invalidate_approval()`, and `consume_approval()`.

- [ ] **Step 1: Write failing idempotency and rollback tests**

```python
def test_stage_completion_is_atomic_and_same_fingerprint_is_idempotent(storage):
    ops = OperationsStorage(storage)
    run = ops.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    first = ops.begin_stage(run.id, WorkflowStage.SYNCING, "sha256:one", NOW)
    ops.complete_stage(first.id, {"synced": True}, WorkflowStage.HEALTH_CHECKED, NOW)
    repeated = ops.begin_stage(run.id, WorkflowStage.SYNCING, "sha256:one", NOW)
    assert repeated.id == first.id
    assert repeated.status == "completed"


def test_failed_stage_increments_consecutive_failures_and_keeps_error(storage):
    ops = OperationsStorage(storage)
    ops.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    attempt = ops.begin_stage("wf-1", WorkflowStage.SYNCING, "sha256:x", NOW)
    ops.fail_stage(attempt.id, "remote unavailable", NOW)
    run = ops.load_workflow("wf-1")
    assert run.consecutive_failures == 1
    assert run.last_error == "remote unavailable"
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_operations_storage.py -q`

Expected: FAIL because `OperationsStorage` is missing.

- [ ] **Step 3: Implement the storage facade**

```python
class OperationsStorage:
    def __init__(self, storage: Storage):
        self.storage = storage
        self.conn = storage.conn

    def begin_stage(
        self,
        workflow_id: str,
        stage: WorkflowStage,
        input_fingerprint: str,
        started_at: datetime,
    ) -> StageAttempt:
        existing = self.conn.execute(
            """
            SELECT * FROM workflow_stage_attempts
            WHERE workflow_id = ? AND stage = ? AND input_fingerprint = ?
            ORDER BY attempt DESC LIMIT 1
            """,
            (workflow_id, stage.value, input_fingerprint),
        ).fetchone()
        if existing is not None and existing["status"] == "completed":
            return _stage_attempt(existing)
        # Insert the next numbered attempt and update the workflow in the same
        # Storage.transaction() block.
```

Use canonical JSON with sorted keys for output/evidence, `_normalize_timestamp`-equivalent UTC formatting inside the new module, and `BEGIN IMMEDIATE` through `Storage.transaction()` for every transition.

- [ ] **Step 4: Add diagnostic and approval uniqueness tests**

Verify repeated diagnostic occurrences increment `occurrence_count`, resolution appends a `diagnostic_events` row, only one approval row is created per fingerprint, and consuming an invalidated approval raises `ValueError`.

- [ ] **Step 5: Run focused tests**

Run: `python -m pytest tests/test_operations_storage.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add trader/operations_storage.py tests/test_operations_storage.py
git commit -m "feat: persist resumable operations state"
```

### Task 3: Structured reconciliation diagnostics and local-only recovery

**Files:**
- Create: `trader/diagnostics.py`
- Modify: `trader/storage.py`
- Modify: `trader/execution.py`
- Create: `tests/test_diagnostics.py`
- Modify: `tests/test_reconciliation.py`
- Modify: `tests/test_execution.py`
- Modify: `tests/test_storage.py`

**Interfaces:**
- Consumes: `OperationsStorage`, `ExecutionService._reconcile_project_orders()`, and project-owned fill attribution.
- Produces: `DiagnosticService.open()`, `resolve()`, `mark_remote_unknown()`, and `repair_derived_state()`.
- Changes: `ACTIVE_ORDER_STATUSES` and `UNRESOLVED_SUBMISSION_STATUSES` include `unknown_remote`.

- [ ] **Step 1: Write failing unknown-remote and recovery tests**

```python
def test_remote_order_detail_failure_freezes_market_and_opens_diagnostic(app, storage):
    order_id = seed_live_order(storage)
    app.live.order_error = TimeoutError("detail timeout")
    summary = ExecutionService(app.config, storage, app.public, app.live).sync(NOW)
    row = storage.conn.execute("SELECT status FROM orders WHERE id = ?", (order_id,)).fetchone()
    assert row["status"] == "unknown_remote"
    assert storage.has_open_order_for_market("market-1") is True
    assert summary.incomplete_orders == 1
    assert open_diagnostic(storage, "remote_order_detail_unavailable") is not None


def test_later_authoritative_sync_resolves_unknown_remote_without_resubmission(app, storage):
    order_id = seed_unknown_remote_order(storage)
    app.live.remote_order = {"id": "remote-1", "status": "ORDER_STATUS_CANCELLED"}
    ExecutionService(app.config, storage, app.public, app.live).sync(NOW)
    assert order_status(storage, order_id) == "cancelled"
    assert open_diagnostic(storage, "remote_order_detail_unavailable") is None
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_diagnostics.py tests/test_execution.py tests/test_storage.py -q`

Expected: FAIL because unknown-remote persistence and structured diagnostics are missing.

- [ ] **Step 3: Implement diagnostic rules**

```python
class DiagnosticService:
    def __init__(self, operations: OperationsStorage):
        self.operations = operations

    def mark_remote_unknown(
        self,
        *,
        local_order_id: int,
        remote_order_id: str,
        error: str,
        now: datetime,
    ) -> None:
        self.operations.upsert_diagnostic(
            code="remote_order_detail_unavailable",
            severity=DiagnosticSeverity.BLOCKER,
            scope_type="order",
            scope_id=str(local_order_id),
            approval_required=True,
            evidence={"remote_order_id": remote_order_id, "error": error},
            recommendation="Synchronize again; do not resubmit while remote state is unknown.",
            now=now,
        )
```

On lookup failure, atomically change the local order status to `unknown_remote` and open the diagnostic. On a later authoritative status, update the order and resolve that exact diagnostic. Keep attribution errors, fee-incomplete fills, partial fills, and stale open orders as separate codes.

- [ ] **Step 4: Add audited local repair**

`repair_derived_state()` may upsert missing project-owned fills, recompute derived risk/position summaries, and resolve diagnostics only from authoritative evidence. It returns an immutable repair summary and writes `diagnostic_events`; it has no live gateway dependency and no remote method calls.

- [ ] **Step 5: Run focused and regression tests**

Run: `python -m pytest tests/test_diagnostics.py tests/test_reconciliation.py tests/test_execution.py tests/test_storage.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add trader/diagnostics.py trader/storage.py trader/execution.py tests/test_diagnostics.py tests/test_reconciliation.py tests/test_execution.py tests/test_storage.py
git commit -m "feat: add fail-closed recovery diagnostics"
```

### Task 4: Resumable T-24 and T-2 workflow orchestration

**Files:**
- Create: `trader/operations.py`
- Create: `tests/test_operations.py`
- Modify: `trader/daily.py`

**Interfaces:**
- Consumes: existing `prepare_daily_run()`, `finalize_daily_run()`, `prepare_t2_run()`, and `finalize_t2_run()`.
- Produces: `WorkflowActions` protocol, `DailyOperationsService.create()`, `resume()`, `status()`, and `AdvanceResult`.
- Produces: `AdvanceResult.required_action` values `research_t24`, `wait_t2`, `research_t2`, `approve_trade`, `investigate`, or `none`.

- [ ] **Step 1: Write failing resume-boundary tests**

```python
def test_resume_stops_at_t24_research_and_reuses_completed_stages(harness):
    first = harness.service.create(source=WorkflowSource.INTERACTIVE, now=NOW)
    assert first.stage is WorkflowStage.AWAITING_T24_RESEARCH
    assert first.required_action == "research_t24"
    second = harness.service.resume(first.workflow_id, now=NOW)
    assert second.required_action == "research_t24"
    assert harness.actions.sync_calls == 1
    assert harness.actions.prepare_t24_calls == 1


def test_t24_completion_emits_one_t2_directive_per_candidate(harness):
    result = harness.finalize_t24_with_research(kickoff=NOW + timedelta(hours=24))
    assert result.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert result.automation_directives[0].scheduled_for == NOW + timedelta(hours=22)
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_operations.py -q`

Expected: FAIL because the operations orchestrator is absent.

- [ ] **Step 3: Define injected deterministic actions**

```python
class WorkflowActions(Protocol):
    def sync_and_settle(self, now: datetime) -> Mapping[str, Any]: ...
    def health(self, now: datetime) -> Mapping[str, Any]: ...
    def prepare_t24(self, hours: int, now: datetime) -> DailyPrepareResult: ...
    def finalize_t24(self, run_id: str, now: datetime) -> DailyFinalizeResult: ...
    def prepare_t2(self, run_id: str, now: datetime) -> T2PrepareResult: ...
    def finalize_t2(self, run_id: str, now: datetime) -> T2FinalizeResult: ...
    def preflight(self, strategy_id: str, now: datetime) -> StrategyPreflightReport: ...
    def report(self, now: datetime) -> Mapping[str, str]: ...
```

The production adapter uses the current app services. Tests use a fake with call counters and no network.

- [ ] **Step 4: Implement stage progression**

```python
def resume(self, workflow_id: str, now: datetime) -> AdvanceResult:
    run = self.operations.load_workflow(workflow_id)
    while run.status is WorkflowStatus.ACTIVE:
        handler = self._handlers[run.stage]
        outcome = handler(run, now)
        if outcome.required_action != "none":
            return outcome
        run = self.operations.load_workflow(workflow_id)
    return self._result(run)
```

Each handler computes a SHA-256 fingerprint from canonical inputs before beginning a stage. Missing research files produce a waiting result, not a failure. A third consecutive failure opens `workflow_stage_repeated_failure`, sets the run `blocked`, and stops automatic progression.

- [ ] **Step 5: Cover restart and supersession**

Add tests that construct a new service over the same database after each stage, prove no repeated sync/prepare on identical fingerprints, and prove a changed market/research input creates a new attempt while preserving the prior output.

- [ ] **Step 6: Run focused tests**

Run: `python -m pytest tests/test_operations.py tests/test_daily.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add trader/operations.py trader/daily.py tests/test_operations.py
git commit -m "feat: orchestrate resumable daily workflow"
```

### Task 5: Snapshot-bound conversational approval

**Files:**
- Create: `trader/approvals.py`
- Create: `tests/test_approvals.py`
- Modify: `trader/storage.py`
- Modify: `trader/execution.py`
- Modify: `trader/operations.py`
- Modify: `tests/test_storage.py`

**Interfaces:**
- Consumes: `StrategyPreflightReport`, executable strategy metadata, `live.configured_funder`, `live.configured_signature_type`, and `ExecutionService.execute()`.
- Produces: `ApprovalSnapshot`, `approval_fingerprint()`, and `ApprovalService.approve_and_execute()`.

- [ ] **Step 1: Write failing phrase/fingerprint tests**

```python
@pytest.mark.parametrize("phrase", ["可以", "确认", "继续", "approved", "批准"])
def test_approval_rejects_ambiguous_language(phrase, approval_service):
    with pytest.raises(ExecutionRejected, match="exact approval phrase"):
        approval_service.approve_and_execute("wf-1", "strategy-1", "fp", phrase, NOW)


def test_price_or_size_change_invalidates_approval(approval_service, fake_execution):
    shown = approval_service.prepare_snapshot("wf-1", "strategy-1", NOW)
    fake_execution.current_ask = shown.current_ask + Decimal("0.01")
    with pytest.raises(ExecutionRejected, match="approval snapshot changed"):
        approval_service.approve_and_execute(
            "wf-1", "strategy-1", shown.fingerprint,
            "批准当前策略", NOW + timedelta(seconds=5),
        )
    assert fake_execution.post_count == 0
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_approvals.py -q`

Expected: FAIL because approval snapshots do not exist.

- [ ] **Step 3: Implement canonical snapshots**

```python
class ApprovalSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    workflow_id: str
    strategy_id: str
    strategy_key: str
    strategy_version: str
    mode: str
    market_id: str
    event_id: str
    token_id: str
    covered_outcomes: tuple[str, ...]
    target_size: Decimal
    limit_price: Decimal
    current_ask: Decimal
    maximum_cost: Decimal
    max_loss: Decimal
    research_id: str
    market_snapshot_id: int
    preflight_at: datetime
    funder_address: str
    signature_type: int
    execution_mode: str


def approval_fingerprint(snapshot: ApprovalSnapshot) -> str:
    payload = snapshot.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()
```

Normalize the funder address to lowercase, preserve decimal strings, require an aware UTC timestamp, and include the latest T-2 research and market snapshot identifiers loaded from storage. Extend `load_executable_strategy()` to expose `research_id`, `market_snapshot_id`, and `instrument_token_id` on the returned strategy namespace.

- [ ] **Step 4: Implement approve/revalidate/consume**

Accept only the two exact phrases. Re-run preflight, rebuild the snapshot, compare the supplied fingerprint with `hmac.compare_digest`, persist the approval, call `ExecutionService.execute(strategy_id, approved=True, now=now)`, then find the new local order by the returned `remote.order_id` and consume the approval with that local order id. If any step before submission changes, invalidate the approval and do not call `post_gtd`.

- [ ] **Step 5: Run approval and execution regression tests**

Run: `python -m pytest tests/test_approvals.py tests/test_execution.py tests/test_batch.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add trader/approvals.py trader/operations.py trader/storage.py trader/execution.py tests/test_approvals.py tests/test_storage.py tests/test_execution.py tests/test_batch.py
git commit -m "feat: bind approval to exact trade snapshot"
```

### Task 6: Internal operations CLI for Codex

**Files:**
- Modify: `trader/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_end_to_end.py`

**Interfaces:**
- Produces commands: `daily-run`, `daily-status`, `daily-approve`, and `diagnostics`.
- Produces stable `--json` output for the repository skill.

- [ ] **Step 1: Write failing parser and no-side-effect tests**

```python
def test_daily_run_background_mode_is_read_only(capsys, operations_app):
    assert main(["daily-run", "--source", "automation", "--read-only", "--json"], app=operations_app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["source"] == "automation"
    assert payload["remote_writes_allowed"] is False
    assert operations_app.live.post_count == 0
    assert operations_app.live.cancel_count == 0


def test_daily_approve_requires_snapshot_and_exact_phrase(capsys, operations_app):
    result = main([
        "daily-approve", "--workflow", "wf-1", "--strategy", "s-1",
        "--fingerprint", "bad", "--phrase", "确认",
    ], app=operations_app)
    assert result == 2
    assert "exact approval phrase" in capsys.readouterr().err
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_cli.py tests/test_end_to_end.py -q`

Expected: FAIL because the commands are absent.

- [ ] **Step 3: Add exact parser contracts**

```text
daily-run [--workflow ID] [--source interactive|automation] [--hours 48]
          [--read-only] [--json]
daily-status [--workflow ID] [--json]
daily-approve --workflow ID --strategy ID --fingerprint SHA256
              --phrase TEXT [--json]
diagnostics [--open-only] [--json]
```

Intercept `daily-approve` in the same manual-mode safety gate as `execute`; the command itself validates the exact phrase and fresh snapshot. Background `daily-run` always forces `remote_writes_allowed=False`, even if the caller omits `--read-only`.

- [ ] **Step 4: Return machine-readable results**

Use `model_dump(mode="json")`/canonical `json.dumps(..., sort_keys=True)` for JSON mode. Include workflow id/stage/status, required action, artifact paths, blockers, approval snapshot/fingerprint, automation directives, and `remote_writes_allowed`.

- [ ] **Step 5: Run CLI and end-to-end tests**

Run: `python -m pytest tests/test_cli.py tests/test_end_to_end.py -q`

Expected: PASS and fake live submit/cancel counters stay zero outside the explicit approval test.

- [ ] **Step 6: Commit**

```powershell
git add trader/cli.py tests/test_cli.py tests/test_end_to_end.py
git commit -m "feat: expose Codex operations commands"
```

### Task 7: Scheduling directives and read-only automation policy

**Files:**
- Create: `trader/automation.py`
- Create: `tests/test_automation.py`
- Modify: `trader/operations.py`

**Interfaces:**
- Produces: `BASE_AUTOMATION_RRULE`, `t2_scheduled_for()`, `build_t2_directive()`, and `BackgroundPolicy.assert_allowed()`.
- Consumes: Task 4 `AutomationDirective` output.

- [ ] **Step 1: Write failing cadence and permission tests**

```python
def test_base_schedule_is_six_hour_beijing_cadence():
    assert BASE_AUTOMATION_RRULE == (
        "RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0"
    )
    assert BASE_AUTOMATION_TIMEZONE == "Asia/Shanghai"


def test_t2_directive_is_exactly_two_hours_before_kickoff():
    kickoff = datetime(2026, 7, 20, 19, 0, tzinfo=UTC)
    directive = build_t2_directive("wf-1", "market-1", kickoff)
    assert directive.scheduled_for == datetime(2026, 7, 20, 17, 0, tzinfo=UTC)


@pytest.mark.parametrize("action", ["submit", "cancel", "replace", "close"])
def test_background_policy_rejects_remote_mutation(action):
    with pytest.raises(PermissionError, match="background remote mutation"):
        BackgroundPolicy().assert_allowed(action)
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_automation.py -q`

Expected: FAIL because the automation policy module is absent.

- [ ] **Step 3: Implement exact schedule helpers**

```python
BASE_AUTOMATION_RRULE = "RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0"
BASE_AUTOMATION_TIMEZONE = "Asia/Shanghai"
REMOTE_MUTATIONS = frozenset({"submit", "cancel", "replace", "close", "reprice"})


def t2_scheduled_for(kickoff: datetime) -> datetime:
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("kickoff must be timezone-aware")
    return kickoff.astimezone(UTC) - timedelta(hours=2)
```

The directive prompt must name the workflow and market, invoke `$run-polymarket-daily`, require background-read-only mode, and explicitly forbid all remote writes.

- [ ] **Step 4: Add idempotent automation-run persistence tests**

Prove repeated base or T-2 results upsert the same logical scheduled occurrence, a missing T-2 result opens `t2_recheck_missing`, and successful completion resolves it.

- [ ] **Step 5: Run focused tests**

Run: `python -m pytest tests/test_automation.py tests/test_operations.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add trader/automation.py trader/operations.py tests/test_automation.py tests/test_operations.py
git commit -m "feat: define safe scheduled operations"
```

### Task 8: Repository skill and Scheduled prompts

**Files:**
- Create: `.agents/skills/run-polymarket-daily/SKILL.md`
- Create: `.agents/skills/run-polymarket-daily/agents/openai.yaml`
- Create: `.agents/skills/run-polymarket-daily/references/workflow.md`
- Create: `.agents/skills/run-polymarket-daily/references/research-schema.md`
- Create: `.agents/skills/run-polymarket-daily/references/safety-rules.md`
- Create: `.agents/skills/run-polymarket-daily/references/automation.md`
- Create: `tests/test_skill_contract.py`
- Modify: `tests/test_packaging.py`

**Interfaces:**
- Consumes: Task 6 CLI JSON contracts and Task 7 scheduling directives.
- Produces: natural-language project operations through `$run-polymarket-daily`.

- [ ] **Step 1: Write failing skill contract tests**

```python
def test_skill_contains_remote_write_and_approval_guards():
    root = PROJECT_ROOT / ".agents/skills/run-polymarket-daily"
    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    safety = (root / "references/safety-rules.md").read_text(encoding="utf-8")
    assert "daily-run" in skill
    assert "批准当前策略" in safety
    assert "never submit" in safety.lower()
    assert "automation" in skill.lower()


def test_automation_reference_pins_cadence_and_t2_behavior():
    text = automation_reference()
    assert "00:00, 06:00, 12:00, 18:00" in text
    assert "Asia/Shanghai" in text
    assert "kickoff minus two hours" in text
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_skill_contract.py tests/test_packaging.py -q`

Expected: FAIL because the repository skill is absent.

- [ ] **Step 3: Initialize the skill with the standard creator**

Read the interface metadata contract before generating `agents/openai.yaml`:

```powershell
Get-Content -Raw C:\Users\Administrator\.codex\skills\.system\skill-creator\references\openai_yaml.md
```

Run:

```powershell
python C:\Users\Administrator\.codex\skills\.system\skill-creator\scripts\init_skill.py run-polymarket-daily --path .agents\skills --resources references --interface display_name="Polymarket Daily Operator" --interface short_description="Run the audited football research and trading workflow" --interface default_prompt="Use $run-polymarket-daily to run or resume today's read-only football workflow."
```

Expected: the skill folder and `agents/openai.yaml` are created without extra README or guide files.

- [ ] **Step 4: Write the concise skill and exact references**

Use this frontmatter:

```yaml
---
name: run-polymarket-daily
description: Run, resume, diagnose, report, or explicitly approve this repository's Polymarket 90-minute football workflow. Use when the user asks to scan matches, research a match, compare conservative/balanced/aggressive strategies, check holdings or performance, continue an interrupted daily run, open the dashboard, handle a diagnostic, or approve the exact displayed strategy.
---
```

The body routes to the three reference files, tells Codex to prefer `--json`, requires evidence-backed web research, and says all deterministic values come from Python/SQLite. `safety-rules.md` lists the two exact approval phrases and every prohibited background/remote action. `automation.md` contains the exact base and T-2 prompts.

- [ ] **Step 5: Validate the skill and tests**

Run:

```powershell
python C:\Users\Administrator\.codex\skills\.system\skill-creator\scripts\quick_validate.py .agents\skills\run-polymarket-daily
python -m pytest tests/test_skill_contract.py tests/test_packaging.py -q
```

Expected: validator reports valid and tests PASS.

- [ ] **Step 6: Commit**

```powershell
git add .agents/skills/run-polymarket-daily tests/test_skill_contract.py tests/test_packaging.py
git commit -m "feat: add conversational daily operator skill"
```

### Task 9: Create and dry-run Codex Scheduled tasks

**Files:**
- Modify: `.agents/skills/run-polymarket-daily/references/automation.md`
- Modify: `tests/test_end_to_end.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: the validated repository skill and safe automation CLI.
- Produces: one recurring project-local Scheduled task and event-specific one-shot T-2 tasks.

- [ ] **Step 1: Add a failing background dry-run test**

```python
def test_scheduled_prompt_completes_read_only_cycle_without_remote_mutation(harness):
    result = harness.run_background_cycle()
    assert result.remote_writes_allowed is False
    assert result.status in {"waiting", "completed", "blocked"}
    assert harness.live.post_count == 0
    assert harness.live.cancel_count == 0
    assert harness.operations.latest_automation_run().kind == "base"
```

- [ ] **Step 2: Run and verify failure, then wire the background adapter**

Run: `python -m pytest tests/test_end_to_end.py::test_scheduled_prompt_completes_read_only_cycle_without_remote_mutation -q`

Expected before adapter: FAIL. Implement the adapter through `DailyOperationsService.resume(..., background=True)` and rerun until PASS.

- [ ] **Step 3: Create the recurring task from Codex desktop**

Create exactly:

```text
Name: Polymarket 六小时只读运营巡检
Project: primary auto-polymarket-trader checkout
Timezone: Asia/Shanghai
RRULE: RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0
Prompt: Use $run-polymarket-daily to resume or create today's workflow in automation read-only mode. Scan the next 48 hours, complete due T-24/T-2 research and read-only preflight, update local SQLite/reports/diagnostics, and report only actionable changes. Never submit, cancel, replace, close, or reprice a real order. If approval is required, display the exact snapshot and wait for the user in an interactive task.
```

Keep the machine on and Codex desktop running. Bind production only after the branch is integrated into the primary checkout; use a manual trigger against the feature worktree for the dry run.

- [ ] **Step 4: Verify one-shot T-2 creation**

Seed a fake T-24 candidate, run the skill manually, verify exactly one one-shot task at kickoff minus two hours, trigger it manually, and confirm no remote write methods were called. Archive the fake one-shot afterward.

- [ ] **Step 5: Update operator documentation**

Document conversational examples, six-hour cadence, T-2 one-shot behavior, Scheduled inbox findings, computer/app availability, exact approval wording, and how to pause the recurring task. Ignore generated local automation/run artifacts without ignoring the checked-in skill.

- [ ] **Step 6: Run the operations suite and static checks**

Run:

```powershell
python -m pytest tests/test_operations_storage.py tests/test_diagnostics.py tests/test_operations.py tests/test_approvals.py tests/test_automation.py tests/test_skill_contract.py tests/test_cli.py tests/test_end_to_end.py -q
python -m ruff check trader tests
python -m compileall -q trader
```

Expected: all tests PASS, Ruff exits 0, compileall exits 0, and dry-run fake live counters remain zero.

- [ ] **Step 7: Commit**

```powershell
git add trader tests README.md AGENTS.md .gitignore .agents/skills/run-polymarket-daily
git commit -m "feat: complete lightweight operations workflow"
```

### Task 10: Full regression and read-only live verification

**Files:**
- Modify only if verification exposes a defect: files owned by Tasks 1-9 and their matching tests.

**Interfaces:**
- Verifies all operations-core interfaces without remote mutation.

- [ ] **Step 1: Run the complete local suite**

Run:

```powershell
python -m pytest -q
python -m ruff check trader tests
python -m compileall -q trader
git diff --check
```

Expected: complete suite PASS, Ruff/compileall/diff checks exit 0.

- [ ] **Step 2: Run public and credentialed read-only checks**

Run through the skill, not by asking the user to type commands:

```text
diagnose configured leagues for 30 days
scan the next 48 hours
sync account, project orders, fills, and positions
run live account preflight
run one strategy preflight only when a current candidate exists
```

Expected: results are recorded and explained; no submit/cancel/replace/close endpoint is invoked. A geoblock or account blocker is a valid fail-closed result.

- [ ] **Step 3: Simulate restart recovery**

Against a temporary database, interrupt after `submitting`, reopen the application, return `unknown_remote`, then provide authoritative `cancelled` evidence. Verify duplicate submission stays blocked throughout and the diagnostic resolves only after authoritative evidence.

- [ ] **Step 4: Commit verification fixes, if any**

```powershell
git add trader tests README.md AGENTS.md .agents/skills/run-polymarket-daily
git commit -m "test: verify local operations workflow"
```

If no files changed, record the exact commands and results in the task handoff without creating an empty commit.
