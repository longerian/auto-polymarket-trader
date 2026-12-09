# Daily strategy plan 20261207T000123Z

Preferred mode: conservative

No order or cancellation was sent.

## m004: AS Roma vs Sporting CP

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.64 | 0.64 | 5 | 9.34 | 1.00 | 30.425985 | 24.340788 | 6.085197 | 3.254803 |
| conservative | NO TRADE | home | 0.64 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261207T000123Z # strategy daily-20261207T000123Z-m004-t2-656ca9c20cf3-1_1_1-conservative --approve
```
