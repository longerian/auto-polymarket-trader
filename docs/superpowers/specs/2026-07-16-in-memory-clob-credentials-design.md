> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# In-memory CLOB credential initialization design

## Context

Authenticated read-only commands currently construct every CLOB client with the
three API values copied from the environment. Those values can become stale or
belong to a different Polymarket credential surface. The first authenticated
request then returns `401 Unauthorized/Invalid api key`; the gateway reacts by
deriving the current CLOB credentials and retrying. Balance discovery creates
multiple candidate clients, so the same noisy probe can happen more than once.

The installed `py_clob_client_v2` SDK and Polymarket's authentication model both
support deriving an existing L2 API credential set from L1 wallet
authentication. The private key remains the authority for signing orders; the
derived API key, secret, and passphrase authenticate CLOB requests.

## Goals

- Derive the existing CLOB L2 credentials once before any authenticated read.
- Keep the derived values in process memory only and reuse them for every SDK
  client created during that command.
- Remove the expected initial 401 without weakening any preflight or execution
  gate.
- Make the manually copied API key, secret, and passphrase unnecessary.
- Fail closed with a sanitized error if credentials cannot be derived.

## Non-goals

- Do not create, rotate, revoke, print, persist, or modify credentials.
- Do not edit Windows user or system environment variables.
- Do not change the funder address, signature type, wallet discovery, risk
  limits, strategy selection, geoblock behavior, approval requirements, or
  order submission code.
- Do not treat Relayer, Builder, Developer, or read-only keys as CLOB L2
  credentials.

## Considered approaches

### 1. Derive once at startup and share in memory (selected)

Build the configured client with the private key, funder, chain ID, and
signature type. Call `derive_api_key()` once, install the returned credentials
on that client, and close over the same object in the factory used for balance
candidate clients.

This matches the SDK's two-level authentication model, avoids stale copied
values, and produces no credential files. It adds one L1-authenticated GET per
live command, which is acceptable for this operator-triggered workflow.

### 2. Validate copied credentials and derive after a 401

This is the existing behavior. It avoids an initial derivation when copied
credentials are correct, but deliberately sends invalid credentials when they
are stale and repeats that behavior for newly created clients.

### 3. Add a credential refresh command that writes configuration

This would preserve zero-derivation startup after a refresh, but it introduces
secret persistence and operator synchronization problems. It is unnecessary
for a script-first workflow.

## Data flow

1. Load `.env.local` without overriding process environment variables.
2. Require `POLYMARKET_PRIVATE_KEY` and `POLYMARKET_FUNDER_ADDRESS`; read
   `POLYMARKET_SIGNATURE_TYPE` with the existing default.
3. Construct the configured SDK client without L2 credentials.
4. Call `derive_api_key()` exactly once.
5. Set the returned credentials on the configured client.
6. Capture those credentials in `sdk_factory`; every balance candidate client
   receives the same in-memory credentials before it performs a request.
7. Construct `PyClobV2Gateway` exactly as before.

`POLYMARKET_API_KEY`, `POLYMARKET_API_SECRET`, and
`POLYMARKET_API_PASSPHRASE` are no longer read or required. Existing Windows
values may remain, but they have no effect on this project.

## Error handling and security

Credential derivation occurs before the gateway is returned. Any failure raises
a dedicated `CredentialInitializationError` with a fixed message and suppresses
the original exception from user-facing output. No credential fields, private
key values, request headers, or response payloads are logged.

The existing one-time 401 recovery inside the gateway remains as a defensive
fallback for long-lived clients. Normal command startup should not enter it.
Candidate clients also retain their existing fallback, but begin with the
already-derived credential object.

## Tests

- Building the gateway works with no API key/secret/passphrase environment
  variables.
- The configured SDK client derives credentials exactly once and receives the
  derived object.
- `.env.local` still supplies private key, funder, and signature type.
- Candidate clients created by account balance discovery receive the same
  derived object and do not need a 401 retry.
- A derivation failure raises only the sanitized initialization error.
- Existing retry, account matching, order mapping, risk, and command tests stay
  green.
- A real `preflight-live` run completes without the previous 401 warning and
  without creating or canceling an order.

## Acceptance criteria

- No copied API credential is required by the live gateway builder.
- A live read-only preflight emits no initial invalid-API-key warning.
- Full tests and Ruff pass.
- The observable account identity and balance results remain unchanged.
- No live order or cancellation is sent during validation.
