> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# In-memory CLOB Credentials Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Initialize current CLOB L2 credentials once from the configured private key and share them in memory so authenticated commands do not probe stale copied credentials.

**Architecture:** `build_live_gateway_from_env()` constructs the configured SDK client without copied L2 values, derives the existing API credential object once, and installs it on that client. Its nested client factory closes over the same object for all balance identity candidates. Initialization failure is sanitized and fails closed before a gateway is returned.

**Tech Stack:** Python 3.14, `py_clob_client_v2`, pytest, Ruff, PowerShell

## Global Constraints

- Call `derive_api_key()` only; do not create, rotate, revoke, print, persist, or modify credentials.
- Keep `POLYMARKET_PRIVATE_KEY` and `POLYMARKET_FUNDER_ADDRESS` required and preserve the existing `POLYMARKET_SIGNATURE_TYPE` default.
- Do not change wallet discovery, risk limits, geoblock behavior, approval requirements, or order submission code.
- Never submit or cancel a live order during verification.

---

### Task 1: Lock down one-time in-memory derivation

**Files:**
- Modify: `tests/test_polymarket_live.py`
- Modify: `trader/polymarket_live.py`

**Interfaces:**
- Consumes: `build_live_gateway_from_env() -> LiveGateway` and SDK methods `derive_api_key()` / `set_api_creds(creds)`.
- Produces: `CredentialInitializationError(RuntimeError)` and a live gateway whose `sdk_factory(signature_type: int, funder: str)` reuses the startup credential object.

- [x] **Step 1: Replace the copied-credential builder assertion with a failing one-time derivation test**

Update the fake SDK client to track `derive_calls`, return the module-level
`derived_creds`, and optionally raise `derive_error`:

```python
def derive_api_key(self):
    self.derive_calls += 1
    if fake_module.derive_error is not None:
        raise fake_module.derive_error
    return fake_module.derived_creds
```

Then require only the private key, funder, and signature type and assert:

```python
gateway = build_live_gateway_from_env()
primary = fake_module.created_clients[0]
candidate = gateway.sdk_factory(1, "0xcandidate")

assert primary.derive_calls == 1
assert primary.creds is fake_module.derived_creds
assert candidate.derive_calls == 0
assert candidate.creds is fake_module.derived_creds
```

- [x] **Step 2: Add a failing sanitized-error test**

```python
fake_module.derive_error = RuntimeError("response contains private material")

with pytest.raises(CredentialInitializationError) as error:
    build_live_gateway_from_env()

assert str(error.value) == "unable to derive Polymarket CLOB API credentials"
assert "private material" not in str(error.value)
```

- [x] **Step 3: Run focused tests and verify RED**

Run:

```powershell
python -m pytest tests/test_polymarket_live.py -k "build_live_gateway_from_env" -q
```

Expected: failures because the builder still requires the three copied API
environment values, the fake has no derivation flow, and
`CredentialInitializationError` is not defined.

- [x] **Step 4: Implement the minimal builder change**

Add the sanitized exception:

```python
class CredentialInitializationError(RuntimeError):
    pass
```

Replace copied `ApiCreds` construction with one configured client and derivation:

```python
sdk = ClobClient(
    "https://clob.polymarket.com",
    key=private_key,
    chain_id=POLYGON_CHAIN_ID,
    signature_type=signature_type,
    funder=funder,
)
try:
    creds = sdk.derive_api_key()
except Exception:
    raise CredentialInitializationError(
        "unable to derive Polymarket CLOB API credentials"
    ) from None
sdk.set_api_creds(creds)

def sdk_factory(candidate_signature_type: int, candidate_funder: str):
    client = ClobClient(
        "https://clob.polymarket.com",
        key=private_key,
        chain_id=POLYGON_CHAIN_ID,
        signature_type=candidate_signature_type,
        funder=candidate_funder,
    )
    client.set_api_creds(creds)
    return client
```

Remove the three `required_env()` calls and the unused `ApiCreds` import.

- [x] **Step 5: Run focused tests and verify GREEN**

Run:

```powershell
python -m pytest tests/test_polymarket_live.py -q
```

Expected: all tests in the file pass, including legacy reactive-retry coverage.

- [x] **Step 6: Commit the tested implementation**

```powershell
git add trader/polymarket_live.py tests/test_polymarket_live.py
git commit -m "fix: derive CLOB credentials before authenticated reads"
```

### Task 2: Update the wallet configuration contract

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: the Task 1 environment contract.
- Produces: operator instructions that require only the private key, funder address, and signature type for authenticated CLOB commands.

- [x] **Step 1: Update both configuration examples**

Remove these lines from the PowerShell and `.env.local` blocks:

```text
POLYMARKET_API_KEY=...
POLYMARKET_API_SECRET=...
POLYMARKET_API_PASSPHRASE=...
```

Add this explanation immediately after the examples:

```text
The live gateway derives the wallet's existing CLOB API credentials once per
command and keeps them in memory only. It does not create, rotate, print, or
persist credentials. Legacy POLYMARKET_API_* values are ignored and may be
removed from the Windows environment.
```

- [x] **Step 2: Verify documentation and formatting**

Run:

```powershell
rg -n "POLYMARKET_API_(KEY|SECRET|PASSPHRASE)|derives the wallet" README.md
git diff --check
```

Expected: only the explanatory legacy reference remains; `git diff --check`
prints nothing and exits successfully.

- [x] **Step 3: Commit the documentation change**

```powershell
git add README.md
git commit -m "docs: simplify CLOB credential setup"
```

### Task 3: Prove regression safety and live read-only behavior

**Files:**
- Verify: `trader/polymarket_live.py`
- Verify: `tests/test_polymarket_live.py`
- Verify: `README.md`

**Interfaces:**
- Consumes: the implementation and documentation from Tasks 1 and 2.
- Produces: test, lint, and live read-only evidence; no source interface changes.

- [x] **Step 1: Run the full automated test suite**

Run:

```powershell
python -m pytest -q
```

Expected: every test passes.

- [x] **Step 2: Run Ruff**

Run:

```powershell
python -m ruff check .
```

Expected: `All checks passed!`

- [x] **Step 3: Run the authenticated read-only preflight**

Run:

```powershell
python trader.py preflight-live
```

Expected: the command reports account-level readiness or an explicit safe
preflight blocker, emits no `Unauthorized/Invalid api key` warning, and performs
no order submission or cancellation.

- [x] **Step 4: Inspect the final diff and repository state**

Run:

```powershell
git diff --check
git status --short --branch
git log -5 --oneline
```

Expected: no uncommitted implementation changes and the new commits are on
`codex/implement-mvp`.

- [x] **Step 5: Push the verified branch**

```powershell
git push origin codex/implement-mvp
```

Expected: the private remote branch advances without creating a pull request or
merging to another branch.
