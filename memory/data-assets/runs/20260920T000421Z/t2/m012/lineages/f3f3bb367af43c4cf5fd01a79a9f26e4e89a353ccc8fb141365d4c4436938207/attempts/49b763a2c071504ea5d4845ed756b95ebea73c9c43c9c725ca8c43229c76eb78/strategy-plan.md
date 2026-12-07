# Daily strategy plan 20260920T000421Z

Preferred mode: conservative

No order or cancellation was sent.

## m012: FC Schalke 04 vs SV 07 Elversberg

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.5 | 0.5 | 5 | 7.43 | 0.50 | 19.039375 | 15.231500 | 3.807875 | 3.622125 |
| conservative | NO TRADE | home | 0.5 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260920T000421Z # strategy daily-20260920T000421Z-m012-t2-49b763a2c071-1_1_1-conservative --approve
```
