# Daily strategy plan 20261025T120715Z

Preferred mode: conservative

No order or cancellation was sent.

## m002: Sevilla FC vs CA Osasuna

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.54 | 0.51 | 5 | 5.47 | 0.50 | 15.10869 | 12.086952 | 3.021738 | 2.448262 |
| conservative | NO TRADE | home | 0.54 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261025T120715Z # strategy daily-20261025T120715Z-m002-t2-c8a4fbc6e0fb-1_1_1-conservative --approve
```
