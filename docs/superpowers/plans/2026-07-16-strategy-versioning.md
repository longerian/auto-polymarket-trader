> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Strategy Versioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add versioned, immutable strategy definitions and instances, shadow evaluation, legacy SQLite migration, execution lifecycle gates, and per-version reporting without changing the two result ledgers.

**Architecture:** A small explicit registry maps a strategy key to the existing deterministic builder. SQLite stores immutable definition metadata plus an immutable snapshot on every generated strategy; migration code backfills legacy rows. Daily generation may evaluate live and shadow definitions together, while only live candidates may be recommended or executed.

**Tech Stack:** Python 3.12, Pydantic 2, SQLite, pytest, Ruff, existing command-line workflow.

## Global Constraints

- Scope remains 90-minute home/draw/away football markets only.
- Do not use Kelly sizing or fabricate new probabilities.
- Do not send or cancel any real order during implementation or verification.
- Preserve existing manual approval, geography, allowance, balance, stale-price, minimum-size, idempotency, and fixed-loss-cap gates.
- Keep actual cash P&L separate from non-cash decision evaluation.
- Use `Decimal` internally and decimal strings at configuration, JSON, and database boundaries.
- New strategy definitions are immutable except for lifecycle transitions.
- An unsupported strategy key, payload schema, or database schema fails closed.

---

### Task 1: Strategy configuration, lifecycle model, and explicit registry

**Files:**
- Create: `trader/strategy_versions.py`
- Modify: `trader/models.py`
- Modify: `trader/config.py`
- Modify: `config.toml`
- Test: `tests/test_config.py`
- Test: `tests/test_strategy_versions.py`

**Interfaces:**
- Produces: `StrategyLifecycle`, `StrategyDefinitionConfig`, `DEFAULT_STRATEGY_DEFINITION`, `canonical_parameters()`, `build_versioned_candidate()`, `decode_strategy_candidate()`, and `strategy_code_revision()`.
- Consumes: existing `build_candidate()`, `FootballMarket`, `ResearchAssessment`, `StrategyMode`, and `StrategyCandidate`.

- [ ] **Step 1: Write failing configuration and registry tests**

```python
def test_default_config_has_one_live_version():
    config = load_config(PROJECT_ROOT / "config.toml")
    assert [(d.key, d.version, d.lifecycle.value) for d in config.strategies] == [
        ("football_1x2_coverage", "1.0.0", "live")
    ]

def test_config_rejects_two_live_versions_for_same_key():
    with pytest.raises(ValidationError, match="one live version"):
        AppConfig.model_validate(_app_data_with_two_live_versions())

def test_registry_builds_existing_candidate_contract(market, assessment):
    candidate = build_versioned_candidate(
        DEFAULT_STRATEGY_DEFINITION,
        market,
        assessment,
        StrategyMode.CONSERVATIVE,
    )
    assert candidate.covered_outcomes == (Outcome.HOME, Outcome.DRAW)

def test_registry_rejects_unknown_key(market, assessment):
    definition = DEFAULT_STRATEGY_DEFINITION.model_copy(update={"key": "unknown"})
    with pytest.raises(LookupError, match="unknown strategy key"):
        build_versioned_candidate(definition, market, assessment, StrategyMode.BALANCED)

def test_decoder_rejects_unknown_payload_schema(candidate):
    with pytest.raises(ValueError, match="unsupported strategy payload schema"):
        decode_strategy_candidate(candidate.model_dump_json(), 99)
```

- [ ] **Step 2: Run tests and verify RED**

Run: `python -m pytest tests/test_config.py tests/test_strategy_versions.py -q`

Expected: collection/import failures for the new lifecycle, config, and registry interfaces.

- [ ] **Step 3: Implement lifecycle, config validation, registry, decoder, and code fingerprint**

```python
class StrategyLifecycle(StrEnum):
    DRAFT = "draft"
    SHADOW = "shadow"
    PAPER = "paper"
    LIVE = "live"
    RETIRED = "retired"

class StrategyDefinitionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    key: NonEmptyString
    version: Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]
    lifecycle: StrategyLifecycle
    payload_schema_version: PositiveInt = 1
    parameters: dict[NonEmptyString, NonEmptyString]

def canonical_parameters(values: Mapping[str, object]) -> str:
    return json.dumps(
        {str(key): str(value) for key, value in sorted(values.items())},
        separators=(",", ":"),
        sort_keys=True,
    )

def decode_strategy_candidate(payload_json: str, schema_version: int):
    if schema_version != 1:
        raise ValueError(f"unsupported strategy payload schema: {schema_version}")
    return StrategyCandidate.model_validate_json(payload_json)
```

`build_versioned_candidate()` accepts only `football_1x2_coverage`, parses
`balanced_single_threshold` as `Decimal`, and delegates to `build_candidate()`.
`strategy_code_revision()` returns `git:<commit>` when available, otherwise a
SHA-256 digest over `strategy.py` and `strategy_versions.py` bytes.

Add one `[[strategies]]` live definition to `config.toml`. Add an `AppConfig`
validator rejecting duplicate `(key, version)` rows and more than one live
version per key.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_config.py tests/test_strategy_versions.py -q`

Expected: all focused tests pass.

- [ ] **Step 5: Commit Task 1**

```powershell
git add trader/models.py trader/config.py trader/strategy_versions.py config.toml tests/test_config.py tests/test_strategy_versions.py
git commit -m "feat: add versioned strategy registry"
```

### Task 2: Ordered SQLite migration and immutable strategy snapshots

**Files:**
- Create: `trader/migrations.py`
- Modify: `trader/schema.sql`
- Modify: `trader/storage.py`
- Modify: `trader/cli.py`
- Test: `tests/test_storage.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `StrategyDefinitionConfig`, `canonical_parameters()`, and `strategy_code_revision()` from Task 1.
- Produces: `apply_migrations(conn, definitions)`, `Storage.register_strategy_definitions()`, and `Storage.save_strategy(strategy_id, research_id, candidate, valid_until, is_baseline=False, *, definition=None, code_revision=None)`.

- [ ] **Step 1: Write failing migration and snapshot tests**

```python
def test_initialize_backfills_legacy_strategy(tmp_path):
    db_path = tmp_path / "legacy.db"
    create_legacy_database(db_path)
    db = Storage.open(db_path)
    db.initialize()
    row = db.conn.execute("SELECT * FROM strategies").fetchone()
    assert row["strategy_definition_id"] is not None
    assert row["decision_phase"] == "T24"
    assert row["payload_schema_version"] == 1
    assert row["definition_lifecycle"] == "live"
    assert row["code_revision"] == "legacy-import"

def test_initialize_is_idempotent(tmp_path):
    db = Storage.open(tmp_path / "db.sqlite")
    db.initialize()
    db.initialize()
    assert db.conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == 1

def test_initialize_rejects_newer_schema(tmp_path):
    db = Storage.open(tmp_path / "db.sqlite")
    db.initialize()
    db.conn.execute("INSERT INTO schema_migrations VALUES (999, 'future', CURRENT_TIMESTAMP)")
    db.conn.commit()
    with pytest.raises(RuntimeError, match="newer database schema"):
        db.initialize()

def test_save_strategy_persists_reproducible_snapshot(storage, candidate):
    strategy_id = save_complete_strategy(storage, candidate)
    row = storage.conn.execute("SELECT * FROM strategies WHERE id = ?", (strategy_id,)).fetchone()
    assert row["market_snapshot_id"] is not None
    assert row["parameters_json"] == '{"balanced_single_threshold":"0.60"}'
    assert row["code_revision"].startswith(("git:", "sha256:"))
```

- [ ] **Step 2: Run migration tests and verify RED**

Run: `python -m pytest tests/test_storage.py tests/test_cli.py -q`

Expected: failures for missing tables, columns, migration functions, and extended save metadata.

- [ ] **Step 3: Implement schema and migration runner**

Add `schema_migrations`, `strategy_definitions`, the partial unique live index,
and nullable compatibility columns to `strategies` in `schema.sql`.

```python
CURRENT_SCHEMA_VERSION = 1

def apply_migrations(conn: sqlite3.Connection, definitions):
    _reject_newer_schema(conn)
    with conn:
        _add_missing_strategy_columns(conn)
        _register_definitions(conn, definitions)
        _backfill_legacy_strategies(conn)
        _validate_strategy_snapshots(conn)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, name, applied_at) "
            "VALUES (1, 'strategy-versioning', CURRENT_TIMESTAMP)"
        )
```

Column addition uses `PRAGMA table_info(strategies)` and one literal
`ALTER TABLE strategies ADD COLUMN` statement per missing column. Backfill derives phase and
timestamp from `research_runs`, selects the registered legacy definition, and
uses `legacy-import` when the strategy predates version tracking.

- [ ] **Step 4: Extend storage initialization and strategy persistence**

```python
def initialize(self, definitions=DEFAULT_STRATEGIES) -> None:
    self.conn.executescript(schema)
    apply_migrations(self.conn, definitions)

def save_strategy(self, strategy_id, research_id, candidate, valid_until,
                  is_baseline=False, *, definition=None, code_revision=None):
    definition = definition or DEFAULT_STRATEGY_DEFINITION
    snapshot = self.resolve_strategy_snapshot(
        research_id=research_id,
        market_id=candidate.market_id,
        definition=definition,
        code_revision=code_revision or strategy_code_revision(),
    )
    self.insert_strategy_snapshot(
        strategy_id=strategy_id,
        candidate=candidate,
        valid_until=valid_until,
        is_baseline=is_baseline,
        snapshot=snapshot,
    )
```

Update `TraderApp.__init__()` to call
`self.storage.initialize(self.config.strategies)` so configured shadow versions
are registered before generation.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_storage.py tests/test_cli.py -q`

Expected: all focused tests pass and repeated initialization leaves one applied migration.

- [ ] **Step 6: Commit Task 2**

```powershell
git add trader/schema.sql trader/migrations.py trader/storage.py trader/cli.py tests/test_storage.py tests/test_cli.py
git commit -m "feat: migrate immutable strategy snapshots"
```

### Task 3: Live and shadow generation with execution lifecycle enforcement

**Files:**
- Modify: `trader/daily.py`
- Modify: `trader/cli.py`
- Modify: `trader/storage.py`
- Modify: `trader/execution.py`
- Test: `tests/test_daily.py`
- Test: `tests/test_execution.py`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Consumes: registered live/shadow definitions and `build_versioned_candidate()`.
- Produces: version-labelled `DailyStrategyComparison` rows and execution blockers for every non-live lifecycle.

- [ ] **Step 1: Write failing shadow generation and execution tests**

```python
def test_daily_generates_live_and_shadow_but_recommends_live(
    tmp_path, storage
):
    prepared = _prepare_one(tmp_path, storage)
    _write_research(prepared.research_dir / "m001.json", "m1")
    config = _config().model_copy(update={"strategies": _live_and_shadow()})
    result = finalize_daily_run(
        storage=storage,
        config=config,
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda strategy_id, now: _preflight_report(
            strategy_id, ready=True
        ),
    )
    decision = result.plan.candidates[0]
    assert len(decision.strategies) == 6
    assert {row.strategy_version for row in decision.strategies} == {"1.0.0", "1.1.0"}
    recommended = next(row for row in decision.strategies if row.strategy_id == decision.recommended_strategy_id)
    assert recommended.lifecycle is StrategyLifecycle.LIVE

def test_shadow_strategy_preflight_is_no_trade(service):
    service, _gateway = service
    service.storage.strategy.definition_lifecycle = "shadow"
    report = service.preflight_strategy("s1", NOW)
    assert report.ready is False
    assert "strategy definition is not live" in report.blockers
```

- [ ] **Step 2: Run focused tests and verify RED**

Run: `python -m pytest tests/test_daily.py tests/test_execution.py tests/test_end_to_end.py -q`

Expected: failures because comparisons have no version metadata and the daily loop processes only risk modes.

- [ ] **Step 3: Generate eligible definitions and label comparisons**

Add `strategy_key`, `strategy_version`, and `lifecycle` to
`DailyStrategyComparison`. Iterate definitions whose lifecycle is `live` or
`shadow`, then iterate `StrategyMode`. Include a sanitized version in the
strategy id and call `save_strategy()` with the exact definition and one
computed code revision for the run.

Only a conservative comparison belonging to the live definition may become
`recommended_strategy_id`. Shadow preflight rows remain visible but include the
blocker `strategy definition is not live`.

- [ ] **Step 4: Enforce lifecycle in exact preflight**

`load_executable_strategy()` returns the current definition lifecycle and
creation lifecycle on its strategy namespace. `ExecutionService.preflight_strategy()`
adds a blocker whenever current lifecycle is not `live`; no later execution path
may remove that blocker.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_daily.py tests/test_execution.py tests/test_end_to_end.py -q`

Expected: all focused tests pass; fake gateways observe no shadow submission.

- [ ] **Step 6: Commit Task 3**

```powershell
git add trader/daily.py trader/cli.py trader/storage.py trader/execution.py tests/test_daily.py tests/test_execution.py tests/test_end_to_end.py
git commit -m "feat: evaluate shadow strategy versions"
```

### Task 4: Version-aware settlement and fail-closed payload decoding

**Files:**
- Modify: `trader/storage.py`
- Modify: `trader/settlement.py`
- Test: `tests/test_storage.py`
- Test: `tests/test_settlement.py`

**Interfaces:**
- Consumes: `decode_strategy_candidate(payload_json, schema_version)`.
- Produces: per-row settlement that records decode blockers without aborting valid strategies on the same market.

- [ ] **Step 1: Write failing mixed-schema settlement test**

```python
def test_settlement_skips_unsupported_payload_and_settles_valid_strategy(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    _seed_market_and_strategies(storage)
    storage.conn.execute(
        "UPDATE strategies SET payload_schema_version = 99 WHERE id = ?",
        ("not-executed",),
    )
    storage.conn.commit()
    valid_id = "executed-hit"
    unsupported_id = "not-executed"
    service = SettlementService(storage, ResolutionPublic(_away_resolution()))
    summary = service.settle(now)
    assert summary.strategy_results == 1
    assert storage.conn.execute(
        "SELECT 1 FROM strategy_results WHERE strategy_id = ?", (valid_id,)
    ).fetchone()
    assert "unsupported strategy payload schema" in latest_audit_payload(storage)
```

- [ ] **Step 2: Run test and verify RED**

Run: `python -m pytest tests/test_settlement.py tests/test_storage.py -q`

Expected: settlement either loads schema 99 as current or aborts the whole market.

- [ ] **Step 3: Route all persisted candidate loads through the decoder**

Replace direct `StrategyCandidate.model_validate_json()` calls in storage and
settlement with `decode_strategy_candidate()`. In settlement, catch only
unsupported/invalid payload errors for the affected strategy, write an
`strategy_payload_blocked` audit event containing strategy id and schema
version, and continue with other strategies. Do not create a result row for the
blocked strategy.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_settlement.py tests/test_storage.py -q`

Expected: valid versions settle and invalid versions remain preserved and blocked.

- [ ] **Step 5: Commit Task 4**

```powershell
git add trader/storage.py trader/settlement.py tests/test_storage.py tests/test_settlement.py
git commit -m "feat: decode persisted strategies by schema version"
```

### Task 5: Per-version reporting and CLI filters

**Files:**
- Modify: `trader/reporting.py`
- Modify: `trader/cli.py`
- Test: `tests/test_reporting.py`
- Test: `tests/test_cli.py`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Produces: `reports/strategy_versions.csv`, `StrategyVersionMetrics`, optional `--strategy-key` and `--strategy-version` report filters.
- Preserves: existing `performance.csv`, equity chart, drawdown chart, and actual/non-cash separation.

- [ ] **Step 1: Write failing grouped-report tests**

```python
def test_report_groups_live_and_shadow_versions_without_mixing_ledgers(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize(definitions=_live_and_shadow())
    _insert_versioned_report_fixtures(storage)
    output = tmp_path / "reports"
    paths = write_report(storage, output, 30, None, None)
    rows = list(csv.DictReader(paths.strategy_versions_csv.open()))
    assert {(row["strategy_version"], row["creation_lifecycle"]) for row in rows} == {
        ("1.0.0", "live"), ("1.1.0", "shadow")
    }
    shadow = next(row for row in rows if row["strategy_version"] == "1.1.0")
    assert shadow["actual_executed_count"] == "0"
    assert shadow["decision_sample_count"] == "1"

def test_report_cli_accepts_strategy_filters():
    assert main(["report", "--strategy-key", "football_1x2_coverage",
                 "--strategy-version", "1.1.0"], app=app) == 0
```

- [ ] **Step 2: Run report tests and verify RED**

Run: `python -m pytest tests/test_reporting.py tests/test_cli.py tests/test_end_to_end.py -q`

Expected: missing report path, columns, aggregation, and CLI arguments.

- [ ] **Step 3: Implement grouped CSV and filters**

Add a second CSV query joining `strategy_results`, `strategies`,
`strategy_definitions`, `research_runs`, and `markets`. Group in Python by key,
version, creation lifecycle, current lifecycle, mode, phase, and league. Emit:

```python
STRATEGY_VERSION_FIELDS = [
    "strategy_key", "strategy_version", "creation_lifecycle",
    "current_lifecycle", "mode", "phase", "league",
    "decision_sample_count", "decision_hit_count", "decision_hit_rate",
    "decision_cumulative_return", "actual_executed_count",
    "actual_realized_pnl", "fee_incomplete_count", "first_observed_at",
    "last_observed_at", "sample_label",
]
```

Actual columns use only `execution_status = 'executed'` with non-null
`realized_pnl`. Decision columns include live, shadow, and paper results but are
labelled separately. Apply optional strategy key/version filters to this CSV
and existing result metrics without changing the equity snapshot series.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run: `python -m pytest tests/test_reporting.py tests/test_cli.py tests/test_end_to_end.py -q`

Expected: all focused tests pass and both CSV files are generated.

- [ ] **Step 5: Commit Task 5**

```powershell
git add trader/reporting.py trader/cli.py tests/test_reporting.py tests/test_cli.py tests/test_end_to_end.py
git commit -m "feat: report performance by strategy version"
```

### Task 6: Documentation, migration rehearsal, and full verification

**Files:**
- Modify: `README.md`
- Modify: `AGENTS.md`
- Test: `tests/test_packaging.py`

**Interfaces:**
- Documents the version lifecycle, shadow safety boundary, configuration example, migration behavior, and report files.
- Verifies the complete project without external writes or real trading calls.

- [ ] **Step 1: Write a failing documentation contract test**

```python
def test_docs_describe_strategy_versioning_and_shadow_gate():
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "[[strategies]]" in readme
    assert "strategy_versions.csv" in readme
    assert "shadow" in readme
    assert "cannot be executed" in readme
```

- [ ] **Step 2: Run the documentation test and verify RED**

Run: `python -m pytest tests/test_packaging.py -q`

Expected: failure because versioning documentation is absent.

- [ ] **Step 3: Update operational documentation**

Document how to create a new shadow version, why parameter changes require a
new semantic version, how promotion/retirement works, how legacy migration is
performed, and how to read `strategy_versions.csv`. State explicitly that
shadow/paper/draft/retired candidates cannot be executed.

- [ ] **Step 4: Run fresh full verification**

Run:

```powershell
python -m pytest -q
python -m ruff check .
python -m compileall -q trader trader.py
git diff --check
```

Expected: all tests pass, Ruff exits 0, compileall exits 0, and diff check is clean.

Create a temporary legacy SQLite fixture through the test suite, initialize it
twice, and generate both report CSVs. Do not run `execute`, `cancel-all`, or any
networked credential command.

- [ ] **Step 5: Commit Task 6**

```powershell
git add README.md AGENTS.md tests/test_packaging.py
git commit -m "docs: explain strategy version lifecycle"
```

- [ ] **Step 6: Review delivery against the specification**

Read `docs/superpowers/specs/2026-07-16-strategy-versioning-design.md` line by
line and verify every non-deferred requirement is represented in code or tests.
Record any intentionally deferred item in the final handoff and do not call the
feature complete while a required item is missing.
