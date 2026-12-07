# Daily strategy plan 20260917T120056Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Tottenham Hotspur FC vs Aston Villa FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.51 | 0.51 | 5 | 7.28 | 0.50 | 19.01882 | 15.215056 | 3.803764 | 3.476236 |
| conservative | NO TRADE | home | 0.51 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260917T120056Z # strategy daily-20260917T120056Z-m001-t2-400177efe3e1-1_1_1-conservative --approve
```
