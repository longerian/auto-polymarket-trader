# Daily strategy plan 20260920T000421Z

Preferred mode: conservative

No order or cancellation was sent.

## m007: Frosinone Calcio vs Como 1907

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.65 | 0.65 | 5 | 11.52 | 1.00 | 38.0952 | 30.476160 | 7.619040 | 3.900960 |
| conservative | NO TRADE | away | 0.65 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260920T000421Z # strategy daily-20260920T000421Z-m007-t2-bc30dfca1e4f-1_1_1-conservative --approve
```
