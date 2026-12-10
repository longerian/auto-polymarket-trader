# Daily strategy plan 20261208T000720Z

Preferred mode: conservative

No order or cancellation was sent.

## m010: VfB Stuttgart vs Lille OSC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.47 | 0.47 | 5 | 6.30 | 0.50 | 15.197335 | 12.157868 | 3.039467 | 3.260533 |
| conservative | NO TRADE | home | 0.47 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261208T000720Z # strategy daily-20261208T000720Z-m010-t2-3ed11a579274-1_1_1-conservative --approve
```
