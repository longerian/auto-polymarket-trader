> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Live position reporting compatibility design

## Context

The reporting tests use normalized position dictionaries with `token_id` and
`avg_price`. Official Polymarket Data API position snapshots are intentionally
stored as raw audit payloads and use `asset` and `avgPrice`. The report's
unrealized-P&L loop indexes the normalized names directly, so the first real
position raises `KeyError: token_id`.

The command also imports Matplotlib before selecting a writable configuration
directory. In the managed Windows environment Matplotlib tries to create its
font cache below the user profile and emits a permission warning.

## Goals

- Generate reports from both normalized test/legacy positions and raw official
  Data API positions.
- Preserve stored payloads byte-for-byte; compatibility belongs at the report
  boundary.
- Skip malformed individual positions instead of failing the entire report.
- Place Matplotlib's cache in a writable system temporary directory before the
  library is imported.
- Preserve midpoint-based unrealized-P&L behavior.

## Non-goals

- Do not rewrite SQLite history or change the sync payload contract.
- Do not use `curPrice`, last-trade price, or Data API `cashPnl` as a replacement
  for the stored market-snapshot midpoint.
- Do not modify strategies, balances, execution, or risk calculations.

## Considered approaches

### 1. Compatibility at the reporting boundary (selected)

Read `token_id`, `asset_id`, or `asset` as the position token, and read
`avg_price` or `avgPrice` as its cost basis. Require token, size, and average
price; skip a row when any is absent. This immediately supports all historical
raw snapshots without mutating them.

### 2. Normalize only during future sync

This keeps reporting simple but leaves existing snapshots broken and discards
some fidelity unless both raw and normalized copies are stored.

### 3. Migrate historical JSON and normalize future sync

This produces one schema but adds a migration for data the application already
knows how to interpret. Rewriting official responses also reduces auditability.

## Data flow

1. `write_report()` selects the latest position snapshot for each account
   observation exactly as before.
2. `_latest_unrealized_pnl()` obtains the latest known market midpoints.
3. A small mapping helper resolves aliases from each position.
4. Rows lacking a token, size, or average price are ignored.
5. Valid rows use `(midpoint - average_price) * size` unchanged.
6. CSV and chart generation proceed even when some positions are unknown.

Before importing Matplotlib, the module sets `MPLCONFIGDIR` only when the
operator has not already supplied it. The default is a dedicated directory
under `tempfile.gettempdir()`; the directory is created if necessary.

## Tests

- A report built from a raw Data API position with `asset` and `avgPrice`
  computes the same midpoint-based unrealized P&L as a normalized position.
- A malformed position without a usable token or cost basis is skipped and the
  report still succeeds.
- Existing normalized-position and empty-database tests stay green.
- The real `report --days 30` command produces CSV and both PNG files without a
  Matplotlib cache permission warning.

## Acceptance criteria

- The current live SQLite database can generate a report successfully.
- No position snapshot is updated or deleted.
- Full pytest and Ruff checks pass.
- No live API request, order, or cancellation is required for report generation.
