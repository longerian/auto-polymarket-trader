> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Daily Decision Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Codex-operated `daily-prepare -> research files -> daily-finalize` workflow that produces conservative-first read-only football strategy recommendations without submitting or cancelling orders.

**Architecture:** Add a focused `trader.daily` module for immutable run artifacts and deterministic decisions. Keep `trader.cli` as orchestration only: public prepare never builds the live gateway, while finalize injects the existing strategy preflight callback or a sanitized global blocker.

**Tech Stack:** Python 3.14, Pydantic, `Decimal`, SQLite, argparse, pytest, Ruff.

## Global Constraints

- Only verified 90-minute football win/draw/loss markets are eligible.
- Codex performs web research; Python adds no LLM or search API dependency.
- Market prices remain the reference probabilities; no probability adjustment or Kelly sizing.
- Research requires evidence, complete ranking, confidence, market consistency, veto reasons, summary, and a non-empty contrary case.
- All three modes are visible, but only conservative mode may be recommended.
- Conservative failure is `NO TRADE`; never fall back to balanced or aggressive.
- Prepare and finalize have no `post_gtd` or `cancel_all` path.
- Real execution remains a separate manual `execute --approve` command.
- Generated `runs/` artifacts never contain secrets and are ignored by git.

---

### Task 1: Strengthen the research contract and conservative default

**Files:**
- Modify: `tests/test_models.py`
- Modify: `tests/test_config.py`
- Modify: `tests/test_research.py`
- Modify: `tests/test_storage.py`
- Modify: `tests/test_strategy.py`
- Modify: `tests/test_execution.py`
- Modify: `tests/test_end_to_end.py`
- Modify: `tests/fixtures/research_high_aligned.json`
- Modify: `trader/models.py`
- Modify: `trader/config.py`
- Modify: `config.toml`
- Modify: `README.md`

**Interfaces:**
- Produces: required `ResearchAssessment.contrary_case: NonEmptyString`.
- Produces: `TradingConfig.strategy_mode == StrategyMode.CONSERVATIVE` by default and in the checked-in config.

- [x] **Step 1: Write failing contract/default tests**

Add:

```python
def test_research_assessment_requires_non_empty_contrary_case():
    data = make_assessment((Outcome.HOME, Outcome.DRAW, Outcome.AWAY)).model_dump()
    data["contrary_case"] = " "
    with pytest.raises(ValidationError):
        ResearchAssessment.model_validate(data)

def test_trading_config_defaults_to_conservative():
    assert TradingConfig().strategy_mode is StrategyMode.CONSERVATIVE
```

- [x] **Step 2: Run tests and verify RED**

Run:

```powershell
python -m pytest tests/test_models.py tests/test_config.py -q
```

Expected: failure because `contrary_case` does not exist and the default is balanced.

- [x] **Step 3: Implement the contract and update every fixture**

Add to `ResearchAssessment`:

```python
contrary_case: NonEmptyString
```

Set both Python and TOML strategy defaults to `conservative`. Add a meaningful
`contrary_case` string to every research constructor and JSON fixture found by:

```powershell
rg -n "ResearchAssessment\(|market_consistency" tests README.md
```

- [x] **Step 4: Verify Task 1**

Run:

```powershell
python -m pytest tests/test_models.py tests/test_config.py tests/test_research.py tests/test_storage.py tests/test_strategy.py tests/test_execution.py tests/test_end_to_end.py -q
```

Expected: all selected tests pass.

- [x] **Step 5: Commit Task 1**

```powershell
git add config.toml README.md trader/config.py trader/models.py tests
git commit -m "feat: require contrary research and prefer conservative"
```

### Task 2: Create deterministic daily prepare artifacts

**Files:**
- Create: `trader/daily.py`
- Create: `tests/test_daily.py`
- Modify: `.gitignore`

**Interfaces:**
- Produces: `prepare_daily_run(storage, public, competition_codes, runs_dir, hours, now) -> DailyPrepareResult`.
- Produces: Pydantic models `DailyManifest`, `DailyCandidate`, and `DailyQuote`.
- Produces: `candidates.json`, `candidates.md`, `research-brief.md`, and an empty `research/` directory.

- [x] **Step 1: Write failing prepare tests**

Tests use a real temporary SQLite `Storage` and a small public adapter returning
complete `FootballMarket` objects. Assert:

```python
result = prepare_daily_run(
    storage, public, ("epl",), tmp_path / "runs", 48, NOW
)
assert result.run_id == "20260713T120000Z"
assert public.scan_calls == 1
assert manifest.candidates[0].candidate_key == "m001"
assert manifest.candidates[0].kickoff_beijing.utcoffset() == timedelta(hours=8)
assert manifest.candidates[0].quotes[0].yes_spread == Decimal("0.02")
assert storage.scalar("SELECT COUNT(*) FROM market_snapshots") == 2
```

Add separate tests for deterministic ordering, explicit `None` quote values,
empty-scan artifacts, and refusing an existing run directory.

- [x] **Step 2: Run prepare tests and verify RED**

Run:

```powershell
python -m pytest tests/test_daily.py -k prepare -q
```

Expected: import failure because `trader.daily` does not exist.

- [x] **Step 3: Implement prepare and atomic artifacts**

Use a fixed UTC+08:00 timezone named `Asia/Shanghai`, a strict run ID format
`%Y%m%dT%H%M%SZ`, `Decimal` spread subtraction, and Pydantic JSON serialization.
Write each file to `<name>.tmp` and atomically replace the destination. Reject
an existing run directory before any database or filesystem mutation. Add
`runs/` to `.gitignore`.

- [x] **Step 4: Verify Task 2**

Run:

```powershell
python -m pytest tests/test_daily.py -k prepare -q
python -m ruff check trader/daily.py tests/test_daily.py
```

Expected: all prepare tests and Ruff pass.

- [x] **Step 5: Commit Task 2**

```powershell
git add .gitignore trader/daily.py tests/test_daily.py
git commit -m "feat: prepare daily football research runs"
```

### Task 3: Finalize research into conservative-first strategy plans

**Files:**
- Modify: `trader/daily.py`
- Modify: `tests/test_daily.py`

**Interfaces:**
- Produces: `finalize_daily_run(storage, config, runs_dir, run_id, now, preflight_strategy, global_blocker=None) -> DailyFinalizeResult`.
- Produces: Pydantic models `DailyStrategyComparison`, `DailyCandidateDecision`, and `DailyStrategyPlan`.
- Consumes: `preflight_strategy(strategy_id: str, now: datetime) -> StrategyPreflightReport` or a sanitized global blocker.

- [x] **Step 1: Write failing finalize tests**

Cover one valid research file and assert all three strategy IDs are saved and
compared. Use a deterministic preflight callback returning real
`StrategyPreflightReport` values. Assert:

```python
assert [row.mode for row in decision.strategies] == list(StrategyMode)
assert decision.decision == "recommend"
assert decision.recommended_strategy_id.endswith("-conservative")
assert preflight_ids == [row.strategy_id for row in decision.strategies]
```

Add separate tests for missing research (`awaiting_research`), invalid research
isolation, ranking mismatch, midpoint ties, conservative blocked while
aggressive is ready (must remain `NO TRADE`), a global credential blocker,
artifact agreement, strict run IDs/path traversal rejection, one-shot finalize,
and zero calls to any order/cancel method.

- [x] **Step 2: Run finalize tests and verify RED**

Run:

```powershell
python -m pytest tests/test_daily.py -k finalize -q
```

Expected: failures because finalize and strategy-plan models do not exist.

- [x] **Step 3: Implement validation, comparison, and decision**

For each research file: resolve only through its manifest key, validate the
market ID, require tradeability, derive normalized midpoint ordering, and reject
any tie or ranking mismatch. Save research and strategies with run-scoped IDs:

```text
daily-<run-id>-<candidate-key>-<mode>
```

Call the injected preflight once per saved mode. A preferred conservative
report is recommendable only when `ready is True`; other modes are comparison
only. Catch per-candidate validation failures without aborting other candidates.
When `global_blocker` is present, create static `NO TRADE` comparisons without
calling preflight. Refuse to overwrite an existing `strategy-plan.json`.

- [x] **Step 4: Verify Task 3**

Run:

```powershell
python -m pytest tests/test_daily.py -q
python -m ruff check trader/daily.py tests/test_daily.py
```

Expected: all daily module tests and Ruff pass.

- [x] **Step 5: Commit Task 3**

```powershell
git add trader/daily.py tests/test_daily.py
git commit -m "feat: finalize daily conservative strategy plans"
```

### Task 4: Wire CLI commands and prove the read-only end-to-end workflow

**Files:**
- Modify: `trader/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_end_to_end.py`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `docs/superpowers/plans/2026-07-15-daily-decision-workflow.md`

**Interfaces:**
- Produces: `python trader.py daily-prepare --hours 48`.
- Produces: `python trader.py daily-finalize --run RUN_ID`.
- Preserves: explicit `execute --strategy STRATEGY_ID --approve` as the only order path.

- [x] **Step 1: Write failing CLI and end-to-end tests**

Add fake-app dispatch tests for both commands and help assertions. Add an
integration test that prepares a run, writes `research/m001.json`, finalizes it,
and asserts `strategy-plan.json` exists while fake live counters remain:

```python
assert live.post_count == 0
assert live.cancel_count == 0
```

Add a missing-credential builder test proving finalize still writes a global
`NO TRADE` plan without leaking the exception message.

- [x] **Step 2: Run CLI/end-to-end tests and verify RED**

Run:

```powershell
python -m pytest tests/test_cli.py tests/test_end_to_end.py -q
```

Expected: failures because the new commands are not parsed or dispatched.

- [x] **Step 3: Implement thin CLI orchestration and documentation**

Add `runs_dir` to `CodexTraderApp`. `daily_prepare` calls the public helper.
`daily_finalize` lazily constructs `ExecutionService`; on credential or gateway
construction failure, pass `"live preflight unavailable: <ExceptionType>"` as
the global blocker without including the exception message. Update README and
AGENTS with the exact operator sequence and no-trade safety boundary. Mark each
finished plan checkbox `[x]`.

- [x] **Step 4: Run full verification**

Run:

```powershell
python -m pytest tests/test_daily.py tests/test_cli.py tests/test_end_to_end.py -q
python -m ruff check .
python -m pytest
python trader.py --help
git diff --check
```

Expected: every command exits `0`, all tests pass, and help lists both daily commands.

- [x] **Step 5: Commit and push**

```powershell
git add AGENTS.md README.md docs/superpowers/plans/2026-07-15-daily-decision-workflow.md trader/cli.py tests/test_cli.py tests/test_end_to_end.py
git commit -m "feat: add Codex-operated daily decision workflow"
git push origin codex/implement-mvp
```
