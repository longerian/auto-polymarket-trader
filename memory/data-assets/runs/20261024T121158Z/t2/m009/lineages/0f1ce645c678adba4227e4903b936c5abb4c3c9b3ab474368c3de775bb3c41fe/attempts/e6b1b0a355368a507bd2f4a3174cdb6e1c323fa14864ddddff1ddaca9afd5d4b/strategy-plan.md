# Daily strategy plan 20261024T121158Z

Preferred mode: conservative

No order or cancellation was sent.

## m009: Genoa CFC vs Venezia FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.45 | 0.45 | 5 | 8.19 | 0.50 | 18.93426 | 15.147408 | 3.786852 | 4.403148 |
| conservative | NO TRADE | home | 0.45 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261024T121158Z # strategy daily-20261024T121158Z-m009-t2-e6b1b0a35536-1_1_1-conservative --approve
```
