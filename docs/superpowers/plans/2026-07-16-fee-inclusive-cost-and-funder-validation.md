> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Fee-inclusive maximum cost and FUNDER validation implementation plan

> Design reference:
> `docs/superpowers/specs/2026-07-16-fee-inclusive-cost-and-funder-validation-design.md`

## Objective

Make every executable strategy reserve principal plus the worst-case Polymarket
V2 taker fee, and make account identity validation prove that the configured
FUNDER is the correct signer or profile/proxy wallet independently of balance
lookup behavior.

## Constraints

- Use `Decimal` for all monetary arithmetic.
- Fail closed on missing, malformed, or unsupported fee information.
- Never round order size upward.
- Do not change strategy selection, risk caps, approval, geoblock, or region
  behavior.
- Validation is read-only; no live order or cancellation may be sent.
- Preserve the existing uncommitted Unix-timestamp compatibility changes in
  `trader/storage.py` and `tests/test_storage.py`.

## Task 1: Add the deterministic platform-fee domain model

**Files**

- Create `trader/fees.py`.
- Create `tests/test_fees.py`.

**Red tests**

Add tests for:

- parsing the observed descriptor `{r: 0.05, e: 1, to: true}`;
- rejecting missing keys, booleans masquerading as numbers, non-finite values,
  negative rate/exponent, non-integral exponent, and invalid `to` values;
- calculating the five-share `0.74` taker fee as `0.04810`;
- upward rounding at six-decimal USDC precision;
- zero maker fee for a taker-only descriptor;
- calculating a maker fee when a descriptor is not taker-only.

Run:

```powershell
python -m pytest tests/test_fees.py -q
```

**Implementation**

Introduce:

- `FeeDescriptorError`;
- immutable `PlatformFeeDescriptor(rate, exponent, taker_only, source)`;
- `parse_platform_fee_descriptor(raw)`;
- `platform_fee(descriptor, price, shares, liquidity_role)`;
- `fee_inclusive_cost(descriptor, price, shares)`.

Validate `0 < price < 1`, non-negative shares, and supported liquidity roles.
Quantize fee upward to `0.000001` USDC. Keep principal unquantized so existing
price/share precision is preserved; maximum cost is principal plus rounded
fee.

## Task 2: Expose authoritative market fees through the live gateway

**Files**

- Modify `trader/polymarket_live.py`.
- Modify `tests/test_polymarket_live.py`.

**Red tests**

Add tests proving that:

- `platform_fee_descriptor(token_id)` resolves the condition through the CLOB
  market-by-token endpoint, then parses the `fd` object returned by the CLOB
  market endpoint;
- a missing condition, missing `fd`, HTTP failure, or malformed descriptor is
  surfaced as a sanitized fee-unavailable error;
- the gateway does not substitute generic `fee_rate_bps` data.

Run:

```powershell
python -m pytest tests/test_polymarket_live.py -q
```

**Implementation**

Extend `LiveGateway` with
`platform_fee_descriptor(token_id) -> PlatformFeeDescriptor`. Query official
CLOB endpoints through the existing HTTP client. Do not cache across preflight
calls, so execution always refreshes the descriptor.

Use a fixed `PlatformFeeUnavailable` public message and suppress raw response
details from user-facing exceptions.

## Task 3: Replace balance-derived account matching with identity proof

**Files**

- Modify `trader/polymarket_live.py`.
- Modify `tests/test_polymarket_live.py`.

**Red tests**

Add cases for:

- signature type `0`: configured FUNDER equals signer;
- signature types `1`, `2`, and `3`: configured FUNDER equals the resolved
  profile/proxy wallet;
- wrong type-1 FUNDER while every balance candidate returns the same positive
  balance;
- profile lookup without a proxy wallet;
- malformed configured, signer, or profile addresses;
- unsupported signature type;
- balance compatibility fallback never changing identity-match truth.

Run the focused account tests:

```powershell
python -m pytest tests/test_polymarket_live.py -k "account_state or funder" -q
```

**Implementation**

Resolve signer and profile wallet as separate values. Do not fall back from a
missing proxy wallet to the configured funder. Add a pure identity validator
that returns `(matches, reason_code)` using normalized Ethereum addresses.

Store `signer_address`, `profile_wallet`, and `account_identity_reason` in the
account-state payload for persistence and diagnostics. Compute
`balance_matches_configured_order` once from identity proof and pass it through
regardless of which read-only balance candidate succeeds. Retain balance
candidate discovery only for precise cash and allowance reads.

## Task 4: Make strategy sizing and diagnostics fee-inclusive

**Files**

- Modify `trader/execution.py`.
- Modify `trader/cli.py`.
- Modify `tests/test_execution.py`.
- Modify `tests/test_cli.py`.

**Red tests**

Add or update tests for:

- `0.74 * 5 + 0.04810 = 3.74810` minimum required cost;
- exact-boundary eligibility when risk budget is `3.74810`;
- a `3.70` budget producing fewer than five shares and `NO TRADE`;
- fee-inclusive sizing, maximum loss, and profit-if-hit at existing fixtures;
- upward fee rounding causing one order-step reduction;
- missing/malformed fee descriptors blocking with no draft;
- execute performing a fresh fee lookup and rejecting a descriptor that
  changes after a prior preview;
- CLI output showing principal, worst-case fee, maximum cost, descriptor source,
  and the fee blocker without secrets.

Run:

```powershell
python -m pytest tests/test_execution.py tests/test_cli.py -q
```

**Implementation**

Extend `StrategyPreflightReport` with:

- `principal`;
- `worst_case_fee`;
- `maximum_cost`;
- `fee_rate`;
- `fee_exponent`;
- `fee_source`.

In `preflight_strategy`, fetch the selected token's descriptor before sizing.
Calculate the worst-case unit cost at the saved maximum limit price, floor the
quantity to `0.01` shares, then recompute rounded fee and decrement by one step
if needed until `maximum_cost <= risk_budget`. Calculate the fee-inclusive
minimum cost and shortfall. Set `OrderDraft.max_loss = maximum_cost`.

Because `execute` already calls `preflight_strategy`, every actual submission
automatically obtains fresh market, account, fee, and budget inputs. Preserve
that single path and assert it in tests.

## Task 5: Reconstruct omitted fill fees safely

**Files**

- Modify `trader/reconciliation.py`.
- Modify `trader/execution.py`.
- Modify `tests/test_reconciliation.py`.
- Modify reconciliation cases in `tests/test_execution.py`.

**Red tests**

Add tests proving that:

- an explicit positive remote fee is preserved;
- a taker fill with a missing or unreliable zero fee is reconstructed from the
  authoritative descriptor;
- a maker fill on a taker-only market remains zero;
- an unknown role or unavailable descriptor remains explicitly unknown and
  emits a sanitized reconciliation audit rather than silently writing zero.

Run:

```powershell
python -m pytest tests/test_reconciliation.py tests/test_execution.py -k "fee or reconcile" -q
```

**Implementation**

Add a pure helper that returns an updated `AttributedFill` using a supplied
descriptor. During project-order reconciliation, call the helper only when the
remote fee is absent or is taker zero. Use the fill's actual price, shares, and
liquidity role. If reconstruction is impossible, retain `None` and record an
audit event; do not affect already-confirmed order attribution.

## Task 6: Preserve compatibility and run full verification

**Files**

- Review all modified files.
- Keep `trader/storage.py` and `tests/test_storage.py` Unix timestamp changes.

Run:

```powershell
python -m pytest -q
python -m ruff check .
python -m compileall trader tests
git diff --check
git status --short
```

Expected outcome: all tests and checks pass, and only intentional files remain
modified.

## Task 7: Read-only live acceptance check

Run the project's authenticated sync and strategy preflight commands against
the already-configured `.env.local`. Do not use `execute`, `daily-execute`, or
`cancel-all`.

Verify:

- type-1 FUNDER matches the official profile/proxy wallet;
- the selected market returns an authoritative V2 fee descriptor;
- maximum cost includes the worst-case taker fee;
- the exhausted daily capacity independently remains a blocker;
- remote order and cancellation counts do not change.

If no currently saved executable strategy has a live fee-bearing token, run
only the account sync and report the market-dependent portion as unverified;
do not create or submit a replacement trade merely for validation.
