# Daily strategy plan 20260917T000347Z

Preferred mode: conservative

No order or cancellation was sent.

## m005: RCD Espanyol de Barcelona vs Elche CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.55 | 0.55 | 5 | 6.77 | 0.50 | 19.036395 | 15.229116 | 3.807279 | 2.962721 |
| conservative | NO TRADE | home | 0.55 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260917T000347Z # strategy daily-20260917T000347Z-m005-t2-ecf3bf22ba43-1_1_1-conservative --approve
```
