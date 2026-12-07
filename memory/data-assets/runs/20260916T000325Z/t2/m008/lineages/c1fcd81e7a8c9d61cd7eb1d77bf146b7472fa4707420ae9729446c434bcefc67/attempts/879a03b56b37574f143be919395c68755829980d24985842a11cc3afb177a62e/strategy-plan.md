# Daily strategy plan 20260916T000325Z

Preferred mode: conservative

No order or cancellation was sent.

## m008: Juventus FC vs NEC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.85 | 0.85 | 5 | 8.89 | 1.00 | 38.06587 | 30.452696 | 7.613174 | 1.276826 |
| conservative | NO TRADE | home | 0.85 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260916T000325Z # strategy daily-20260916T000325Z-m008-t2-879a03b56b37-1_1_1-conservative --approve
```
