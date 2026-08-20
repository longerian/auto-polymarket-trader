> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Fee-inclusive maximum cost and strong FUNDER validation design

## Context

The first live order exposed two safety gaps in the execution path.

First, strategy preflight currently treats `price * shares` as the full cost.
The exchange charged a separate V2 platform fee, so a five-share order at
`0.74` consumed `3.74810` USDC rather than the reported `3.70` USDC. This can
understate the minimum funding requirement, over-allocate a risk budget, and
make displayed profit and maximum loss incorrect.

Second, the current account check treats a successful collateral balance read
with the configured funder and signature type as proof that the order identity
matches. For proxy-wallet accounts, the CLOB balance endpoint can return the
same balance even when the supplied funder is wrong. That produced a false
positive preflight and the order server later rejected the maker address.

## Goals

- Include the worst-case taker platform fee in every pre-trade cost, sizing,
  minimum-order, profit, and maximum-loss calculation.
- Fail closed when an authoritative fee descriptor is unavailable or invalid.
- Revalidate the fee immediately before submission so a stale preview cannot
  bypass the cost limit.
- Validate the configured funder from wallet identity, not from whether a
  balance request succeeds.
- Preserve enough account identity detail for diagnostics without printing
  private keys, credentials, or unredacted wallet addresses in normal CLI
  output.
- Record a deterministic platform fee for fills when the remote trade payload
  omits it but the market descriptor provides enough information.

## Non-goals

- Do not change strategy ranking, coverage modes, research behavior, entry
  approval, geographic checks, daily limits, or settlement rules.
- Do not introduce Kelly sizing, market orders, fee speculation, or a
  configurable zero-fee fallback.
- Do not attempt a live order as part of validation.
- Do not treat the Polymarket Developer, Builder, or Relayer address as the
  trading funder.

## Considered approaches

### 1. Inline checks in preflight

Query the fee and compare the funder directly inside the existing preflight
functions. This is the smallest patch, but it duplicates fee semantics across
preview, execution, reconciliation, and reporting and makes later fee changes
easy to apply inconsistently.

### 2. Shared fee quote and account identity validation (selected)

Expose an authoritative, typed fee quote through the live gateway and keep the
cost arithmetic deterministic in the execution layer. Separately resolve the
signer, profile/proxy wallet, configured funder, and signature type, then apply
explicit identity rules. Preview and execution use the same preflight path,
while reconciliation can reuse the fee formula when a fill omits its fee.

This adds a small domain boundary but gives one definition of maximum cost and
one auditable source of account-match truth.

### 3. Trust SDK fee-rate and order-server rejection

Use the SDK's generic fee-rate endpoint and rely on the server to reject a bad
maker. In live observation the generic value and trade payload did not reflect
the actual V2 platform charge, while server rejection happens after local
preflight. This approach is not safe enough.

## Authoritative fee source

For the selected outcome token, the gateway resolves the token's condition ID
and reads its CLOB market information. The V2 fee descriptor supplies:

- the platform rate `r`;
- the exponent `e`;
- whether the charge applies to taker execution.

The generic `fee_rate_bps` field and a missing or zero fee in a remote trade
payload are not authoritative for this calculation. A fee descriptor is valid
only when its numeric values are finite, non-negative, and internally
consistent. Missing, malformed, or unsupported descriptors block preflight.

Even when the submitted limit order may rest as maker, sizing assumes the
order immediately takes liquidity. Maker execution can cost less; it must not
cause the pre-trade maximum to be understated.

## Fee and maximum-cost calculations

All arithmetic uses `Decimal`. For a buy order with limit price `p`, share
quantity `q`, platform rate `r`, and exponent `e`, the worst-case taker fee is:

```text
fee_per_share = r * (p * (1 - p)) ^ e
raw_fee = q * fee_per_share
fee = ceil_to_usdc_precision(raw_fee)
principal = p * q
maximum_cost = principal + fee
profit_if_hit = q - maximum_cost
maximum_loss = maximum_cost
```

The fee is rounded upward to the collateral precision used by the exchange.
This is deliberately conservative. For the observed example:

```text
p = 0.74
q = 5
r = 0.05
e = 1
principal = 3.70
fee = 5 * 0.05 * 0.74 * 0.26 = 0.04810
maximum_cost = 3.74810
```

Because fee per share is fixed at the strategy limit price, the initial share
target is:

```text
worst_case_unit_cost = p + fee_per_share
target_shares = floor_to_order_step(risk_budget / worst_case_unit_cost)
```

The implementation then computes the rounded fee and maximum cost for that
quantity. If upward fee rounding puts the total above the budget, it reduces
the quantity by one order step until the invariant holds:

```text
maximum_cost <= risk_budget
```

It never rounds quantity upward. The minimum-order diagnostic becomes:

```text
minimum_required_cost =
    principal(minimum_shares) + worst_case_taker_fee(minimum_shares)
```

## Preflight and execution behavior

The preflight report adds explicit principal, worst-case fee, maximum cost,
and fee-source diagnostics. Existing `max_loss` becomes fee-inclusive. The
order draft carries the same fee-inclusive maximum loss so persisted risk
reservations cannot use the old principal-only amount.

Preflight returns `NO TRADE` and no executable draft when:

- the fee descriptor cannot be resolved;
- the descriptor is malformed or unsupported;
- the fee-inclusive target is below the exchange minimum;
- fee-inclusive maximum cost exceeds an existing hard limit;
- strong account identity validation fails.

`execute` reruns the same live preflight immediately before order submission.
It must use the refreshed order book, fee descriptor, balance, allowance, and
account identity. A previously eligible preview does not authorize submission
when any of those inputs deteriorate.

## Strong FUNDER identity rules

The gateway derives the signer address locally from the configured private key
and resolves the user's Polymarket profile/proxy wallet through the official
profile endpoint. It normalizes all addresses before comparison.

The account match rules are:

- For an EOA signature type, the configured funder must equal the derived
  signer address.
- For a supported proxy or smart-wallet signature type, the configured funder
  must equal the resolved Polymarket profile/proxy wallet.
- An unknown signature type, missing signer, missing required proxy wallet,
  malformed address, or mismatch is a hard failure.

Collateral balance and allowance are still required execution inputs, but a
successful balance response is never evidence that the funder is correct. The
gateway may try read-only balance compatibility candidates to obtain account
state; none of those fallbacks may change the identity-match result.

The account-state model exposes the match result and a sanitized reason code,
such as `matched_eoa`, `matched_proxy`, `funder_signer_mismatch`,
`funder_proxy_mismatch`, `proxy_unresolved`, or
`unsupported_signature_type`. Normal CLI output shows only redacted addresses.

## Fill fee reconciliation

When a remote fill provides a positive, authoritative fee amount, the ledger
uses it. When the field is missing or known to be an unreliable zero, the
gateway/reconciliation path calculates the V2 platform fee from the fill
price, fill shares, liquidity role, and the same market descriptor.

- Taker fills receive the descriptor-based platform fee.
- Maker fills receive zero when the descriptor states taker-only charging.
- If role or descriptor is insufficient to calculate a reliable historical
  fee, the value remains explicitly unknown rather than silently zero.

This reconciliation behavior improves accounting accuracy but does not alter
the pre-trade rule: preflight always reserves the worst-case taker fee.

## Error handling and security

- Fee and identity errors use fixed, sanitized messages.
- Private keys, derived CLOB credentials, API secrets, and full wallet
  addresses are never logged.
- Descriptor payloads are not dumped when they may include unrelated server
  metadata.
- Read-only validation performs no order creation, cancellation, or approval
  mutation.
- No proxy, region, or geoblock behavior is changed.

## Tests

Unit and integration-style fake-gateway tests cover:

- exact fee calculation for the observed `0.74`, five-share example;
- fee-inclusive sizing just below, exactly at, and above the risk boundary;
- upward fee rounding and downward quantity correction;
- fee-inclusive minimum required cost and `NO TRADE` below five shares;
- missing, malformed, negative, and unsupported fee descriptors;
- execution re-preflight when the fee changes after preview;
- fee-inclusive draft maximum loss and profit-if-hit;
- correct EOA funder validation;
- correct proxy-wallet funder validation;
- a wrong proxy funder that can still read the correct balance;
- unresolved proxy wallet and unsupported signature type;
- missing remote fill fee, taker reconstruction, and maker zero-fee handling;
- zero remote order and cancellation side effects for every rejected case;
- sanitized CLI diagnostics.

The full existing test suite, Ruff checks, compile checks, and whitespace checks
must remain green.

## Read-only acceptance validation

After implementation, run the authenticated account sync and a live strategy
preflight only. Acceptance requires:

- the configured type-1 funder matches the resolved profile/proxy wallet;
- the report displays a fee-inclusive maximum cost;
- unavailable fee data produces `NO TRADE`;
- no live order or cancellation is sent;
- today's exhausted daily trade budget remains enforced independently.

## Acceptance criteria

- No executable draft can understate maximum cost by excluding the platform
  fee.
- The five-share `0.74` example reports `3.74810` USDC maximum cost.
- A balance read cannot make a wrong funder appear matched.
- Preview and execution share the same fee and identity gates.
- Actual or deterministically reconstructed fill fees are persisted without
  treating missing data as zero.
- All automated and read-only live validations pass without trading.
