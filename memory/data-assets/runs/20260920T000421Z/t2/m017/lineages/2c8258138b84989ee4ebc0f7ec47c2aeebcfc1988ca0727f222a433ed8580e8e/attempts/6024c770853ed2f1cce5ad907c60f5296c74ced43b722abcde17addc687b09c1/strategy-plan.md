# Daily strategy plan 20260920T000421Z

Preferred mode: conservative

No order or cancellation was sent.

## m017: SC Paderborn 07 vs TSG 1899 Hoffenheim

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.57 | 0.57 | 5 | 13.08 | 1.00 | 38.07948 | 30.463584 | 7.615896 | 5.464104 |
| conservative | NO TRADE | away | 0.57 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260920T000421Z # strategy daily-20260920T000421Z-m017-t2-6024c770853e-1_1_1-conservative --approve
```
