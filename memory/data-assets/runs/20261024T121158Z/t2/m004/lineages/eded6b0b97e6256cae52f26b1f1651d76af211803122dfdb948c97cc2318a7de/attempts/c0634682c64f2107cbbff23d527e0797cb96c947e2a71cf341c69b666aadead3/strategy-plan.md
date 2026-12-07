# Daily strategy plan 20261024T121158Z

Preferred mode: conservative

No order or cancellation was sent.

## m004: Hull City AFC vs Brentford FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.59 | 0.59 | 5 | 12.59 | 1.00 | 37.901885 | 30.321508 | 7.580377 | 5.009623 |
| conservative | NO TRADE | away | 0.59 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261024T121158Z # strategy daily-20261024T121158Z-m004-t2-c0634682c64f-1_1_1-conservative --approve
```
