# Daily strategy plan 20260920T000421Z

Preferred mode: conservative

No order or cancellation was sent.

## m009: Bayer 04 Leverkusen vs RB Leipzig

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.53 | 0.53 | 5 | 7.02 | 0.50 | 19.040175 | 15.232140 | 3.808035 | 3.211965 |
| conservative | NO TRADE | home | 0.53 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260920T000421Z # strategy daily-20260920T000421Z-m009-t2-9d423879d730-1_1_1-conservative --approve
```
