# Daily strategy plan 20260920T000421Z

Preferred mode: conservative

No order or cancellation was sent.

## m005: Manchester City FC vs Sunderland AFC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.73 | 0.73 | 5 | 10.29 | 1.00 | 38.06554 | 30.452432 | 7.613108 | 2.676892 |
| conservative | NO TRADE | home | 0.73 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260920T000421Z # strategy daily-20260920T000421Z-m005-t2-191fd3876896-1_1_1-conservative --approve
```
