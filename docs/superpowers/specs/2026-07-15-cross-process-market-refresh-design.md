> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Cross-Process Market Refresh Design

## Context

`daily-prepare` discovers a Polymarket football event and persists both its
moneyline `market_id` and Gamma `event_id`. A later `daily-finalize` command runs
in a new process. `PublicPolymarket` currently keeps the market-to-event mapping
only in memory, so the new process falls back to requesting
`/events/<market_id>`. Gamma expects an event ID at that endpoint. For the first
live run, `/events/2891165` returned 404 while `/events/694581` returned 200.

This failure occurs before the strategy-specific order-book and minimum-order
checks. It is unrelated to wallet signing, geoblocking, or order submission.

## Goals

- Refresh a saved market correctly in a new CLI process.
- Use the persisted event ID and competition as the authoritative refresh
  identity.
- Fix both strategy preflight and the standalone `quote` command.
- Preserve the existing fail-closed behavior and all manual execution gates.

## Non-Goals

- No changes to strategy selection, sizing, risk caps, or minimum-order logic.
- No changes to credentials, signatures, wallet identity, or geoblock handling.
- No new order submission or cancellation behavior.
- No Gamma discovery request is added to the normal refresh path.

## Chosen Approach

Use the already-persisted `markets.event_id` and `markets.league` values.

1. Storage exposes the persisted market identity for a market ID.
2. `load_executable_strategy` includes `event_id` and `league` in the returned
   strategy context.
3. `ExecutionService.preflight_strategy` passes that identity explicitly to
   `PublicPolymarket.refresh_market`.
4. The standalone `quote` command loads the same identity from storage before
   refreshing.
5. `PublicPolymarket.refresh_market` prefers the explicit identity. Its
   in-memory mapping remains useful for same-process scan-and-refresh calls.

This avoids an extra network lookup and fixes every saved-market refresh path,
not only the daily workflow.

## Interfaces and Data Flow

`Storage.load_market_identity(market_id)` returns the saved `event_id` and
`league`, or raises `LookupError` when the market is unknown.

`PublicPolymarket.refresh_market` accepts optional keyword-only `event_id` and
`league` arguments. Resolution order is:

1. explicit persisted identity;
2. same-process in-memory mapping;
3. fail closed with a clear market-identity error.

The method must never silently substitute `market_id` for a missing event ID.
After fetching the event, existing 90-minute rules, negative-risk shape,
three-outcome parsing, token mapping, and live order-book attachment still run
unchanged.

Strategy preflight continues in this order:

1. load strategy and persisted market identity;
2. run account-level read-only preflight;
3. refresh the exact Gamma event and CLOB books;
4. validate current ask, approved price, tick size, minimum shares, and risk
   budget;
5. return READY or NO TRADE without creating or cancelling an order.

## Error Handling

- Missing persisted identity is a hard failure; no guessed endpoint is used.
- Gamma or CLOB failures remain `PublicDataUnavailable` and block execution.
- A refreshed event that no longer satisfies verified 90-minute 1X2 rules is
  rejected.
- Existing report sanitization continues to prevent credential or exception
  details from leaking into daily artifacts.

## Testing

- Add a storage test proving saved `event_id` and `league` are returned.
- Add a public-client test proving explicit event identity works without a
  prior scan in the same process.
- Add an execution test proving strategy preflight passes the persisted event
  identity to the public client.
- Add or update an end-to-end daily test that uses separate prepare/finalize
  process state and reaches the real strategy gates instead of failing on an
  incorrect event URL.
- Run the focused tests first, then the complete pytest and Ruff suites.
- Re-run the existing live daily strategy preflight. It must reach current ask,
  tick size, minimum-order, and risk-budget evaluation while sending no order
  or cancellation.

## Security and Operational Boundary

This change is read-path plumbing only. `daily-finalize` remains incapable of
submitting an order. Real execution still requires the separate manual
`execute --strategy <id> --approve` command and must pass a fresh full
preflight.
