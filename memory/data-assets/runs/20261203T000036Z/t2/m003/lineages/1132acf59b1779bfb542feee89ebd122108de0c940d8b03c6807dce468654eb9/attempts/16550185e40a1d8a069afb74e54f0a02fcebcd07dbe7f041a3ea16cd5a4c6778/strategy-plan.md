# Daily strategy plan 20261203T000036Z

Preferred mode: conservative

No order or cancellation was sent.

## m003: Bologna FC 1909 vs AS Roma

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.55 | 0.55 | 5 | 5.41 | 0.50 | 15.212245 | 12.169796 | 3.042449 | 2.367551 |
| conservative | NO TRADE | away | 0.55 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261203T000036Z # strategy daily-20261203T000036Z-m003-t2-16550185e40a-1_1_1-conservative --approve
```
