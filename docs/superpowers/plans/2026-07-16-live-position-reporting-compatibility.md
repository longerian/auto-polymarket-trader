> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Live Position Reporting Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make performance reports accept raw Polymarket Data API positions and use a writable Matplotlib cache without changing stored history.

**Architecture:** The report reader resolves field aliases at its input boundary and skips incomplete individual positions. Matplotlib receives a dedicated temporary config directory before import; every calculation and storage contract remains unchanged.

**Tech Stack:** Python 3.14, SQLite, Matplotlib, pytest, Ruff

## Global Constraints

- Preserve raw `position_snapshots.payload_json`; no data migration or rewrite.
- Keep midpoint-based unrealized P&L and never substitute last-trade or Data API P&L fields.
- Do not call live APIs or alter strategy, balance, risk, or execution behavior.
- Use `MPLCONFIGDIR` supplied by the operator; create a temp default only when it is absent.

---

### Task 1: Accept raw and incomplete position payloads

**Files:**
- Modify: `tests/test_reporting.py`
- Modify: `trader/reporting.py`

**Interfaces:**
- Consumes: position dictionaries from `position_snapshots.payload_json`.
- Produces: `_position_field(position: dict[str, Any], *names: str) -> Any | None` used by `_latest_unrealized_pnl()`.

- [x] **Step 1: Write a failing raw-position report test**

Insert an account row, midpoint snapshot, and raw position snapshot whose
position is:

```python
{
    "asset": "yes-home",
    "size": "10",
    "avgPrice": "0.40",
    "curPrice": "0.90",
}
```

Use midpoint 0.60 and assert CSV `unrealized_pnl` is `2.00`.

- [x] **Step 2: Write a failing malformed-position resilience test**

Store positions missing `asset` or `avgPrice`, call `write_report()`, and assert
the command succeeds with CSV `unrealized_pnl` equal to `0.00`.

- [x] **Step 3: Run focused tests and verify RED**

Run:

```powershell
python -m pytest tests/test_reporting.py -k "raw_data_api or incomplete_position" -q
```

Expected: the raw test fails with `KeyError: token_id`; the incomplete test also
fails instead of producing a report.

- [x] **Step 4: Implement alias resolution and row skipping**

Replace direct indexing in `_latest_unrealized_pnl()` with:

```python
token_id = _position_field(position, "token_id", "asset_id", "asset")
size = _position_field(position, "size")
avg_price = _position_field(position, "avg_price", "avgPrice")
if token_id in (None, "") or size is None or avg_price is None:
    continue
token_key = str(token_id)
if token_key not in midpoints:
    continue
total += (midpoints[token_key] - _decimal(avg_price)) * _decimal(size)
```

Add:

```python
def _position_field(position: dict[str, Any], *names: str) -> Any | None:
    for name in names:
        value = position.get(name)
        if value is not None:
            return value
    return None
```

- [x] **Step 5: Run all reporting tests and verify GREEN**

Run:

```powershell
python -m pytest tests/test_reporting.py -q
```

Expected: all reporting tests pass.

- [x] **Step 6: Commit position compatibility**

```powershell
git add trader/reporting.py tests/test_reporting.py
git commit -m "fix: report raw Polymarket positions"
```

### Task 2: Give Matplotlib a writable default cache

**Files:**
- Modify: `trader/reporting.py`

**Interfaces:**
- Consumes: optional `MPLCONFIGDIR` process environment value.
- Produces: a writable default `<system-temp>/auto-polymarket-trader-matplotlib` before `import matplotlib`.

- [x] **Step 1: Configure the default before importing Matplotlib**

Add `tempfile` and move `Path` above the Matplotlib import. Before
`import matplotlib`, add:

```python
if "MPLCONFIGDIR" not in os.environ:
    _matplotlib_config_dir = (
        Path(tempfile.gettempdir()) / "auto-polymarket-trader-matplotlib"
    )
    _matplotlib_config_dir.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(_matplotlib_config_dir)
```

- [x] **Step 2: Run the real local report command**

Run:

```powershell
python trader.py report --days 30
```

Expected: exit code 0, no Matplotlib cache permission warning, and the command
prints the CSV path.

- [x] **Step 3: Verify all three report artifacts**

Run:

```powershell
Get-Item reports/performance.csv, reports/equity.png, reports/drawdown.png
```

Expected: all files exist and have non-zero lengths.

- [x] **Step 4: Commit cache initialization**

```powershell
git add trader/reporting.py
git commit -m "fix: use writable Matplotlib cache"
```

### Task 3: Complete project verification

**Files:**
- Verify: `trader/reporting.py`
- Verify: `tests/test_reporting.py`
- Verify: `.env.example`
- Update: `docs/superpowers/plans/2026-07-16-in-memory-clob-credentials.md`
- Update: `docs/superpowers/plans/2026-07-16-live-position-reporting-compatibility.md`

**Interfaces:**
- Consumes: both July 16 fixes.
- Produces: a clean, tested, pushed `codex/implement-mvp` branch.

- [x] **Step 1: Remove obsolete CLOB API variables from `.env.example`**

The final file must contain exactly:

```text
POLYMARKET_PRIVATE_KEY=
POLYMARKET_FUNDER_ADDRESS=
POLYMARKET_SIGNATURE_TYPE=
```

- [x] **Step 2: Run all tests and lint**

Run:

```powershell
python -m pytest -q
python -m ruff check .
git diff --check
```

Expected: every test passes, Ruff reports `All checks passed!`, and diff check
prints nothing.

- [x] **Step 3: Record completed plan steps and commit documentation**

Mark executed steps `[x]` in both July 16 implementation plans, then run:

```powershell
git add .env.example docs/superpowers/plans/2026-07-16-*.md
git commit -m "docs: complete July 16 verification plans"
```

- [x] **Step 4: Inspect state and push**

Run:

```powershell
git status --short --branch
git log -10 --oneline
git push origin codex/implement-mvp
```

Expected: the branch is clean and synchronized with the private remote, with no
pull request or merge created.
