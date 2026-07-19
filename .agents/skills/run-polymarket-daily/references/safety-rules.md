# Safety rules

Apply these rules before any operation that approaches live execution. Fail
closed when evidence is incomplete.

## Require exact approval

Accept only one of these exact, case-sensitive phrases:

- `批准当前策略`
- `approve the current strategy`

Do not interpret “continue”, “okay”, “confirmed”, “同意”, “可以”, or any other
language as trading approval. Bind approval to the displayed workflow, strategy,
fingerprint, market/event/token, covered outcomes, price, size, fee-inclusive
maximum cost, maximum loss, research and market snapshots, account/risk state,
preflight time, funder, signature type, and execution mode.

Retrieve a fresh `daily-status --json`, present the complete snapshot, and use:

```text
python trader.py daily-approve --workflow <workflow-id> --strategy <strategy-id> --fingerprint <fingerprint> --phrase <exact-phrase> --json
```

In PowerShell, quote the multi-word English phrase exactly:

```text
python trader.py daily-approve --workflow <workflow-id> --strategy <strategy-id> --fingerprint <fingerprint> --phrase "approve the current strategy" --json
```

Any material change invalidates approval. Show the new snapshot and require a
new exact phrase. Never reuse, broaden, or infer approval.

## Forbid unattended and recovery mutations

Never submit a real order in automation, scheduled work, diagnostics, recovery,
testing, or verification. Never cancel, replace, close, reprice, chase, top up,
or resubmit a real order in those paths. Never call an exchange endpoint
directly; use only the deterministic guarded workflow.

Automatic recovery may repair derived local state only when backed by
authoritative remote-read evidence and an audit event. An unavailable remote
order detail remains `unknown_remote`; never guess a terminal state or allow a
duplicate submission.

## Keep every hard gate

Stop on missing or stale T-2 research, unknown remote order state, geography
restriction, account/funder mismatch, fee uncertainty, minimum-size failure,
stale price, insufficient balance or allowance, exhausted risk, unclear
90-minute settlement, non-live strategy definition, or failed preflight. Do not
bypass geography controls or route through a proxy to evade restrictions. Do not
round a risk-sized order upward to meet an exchange minimum. Do not switch to a
riskier strategy mode merely because conservative is unavailable.

## Protect secrets

Never print, store in artifacts, cite, or expose a private key, API key, API
secret, passphrase, relayer credential, environment dump, or full authenticated
payload. Do not place secrets in prompts, command output, SQLite, reports, logs,
diagnostics, dashboard data, commits, or screenshots. Funder addresses and
signature types may appear only where required as non-secret approval metadata.
