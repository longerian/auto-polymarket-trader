# Daily strategy plan 20261019T000423Z

Preferred mode: conservative

No order or cancellation was sent.

## m004: FC Porto vs PSV

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.65 | 5 | 11.56 | 1.00 | 38.227475 | 30.581980 | 7.645495 | 3.914505 |
| conservative | NO TRADE | home | 0.65 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261019T000423Z # strategy daily-20261019T000423Z-m004-t2-8d1b50e2c352-1_1_1-conservative --approve
```
