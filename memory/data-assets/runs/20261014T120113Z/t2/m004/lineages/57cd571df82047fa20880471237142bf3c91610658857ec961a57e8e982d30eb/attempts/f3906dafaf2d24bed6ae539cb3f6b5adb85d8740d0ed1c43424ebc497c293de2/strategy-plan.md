# Daily strategy plan 20261014T120113Z

Preferred mode: conservative

No order or cancellation was sent.

## m004: KKS Lech Poznań vs Bayer 04 Leverkusen

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.7 | 0.7 | 5 | 10.72 | 1.00 | 38.0828 | 30.466240 | 7.616560 | 3.103440 |
| conservative | NO TRADE | away | 0.7 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261014T120113Z # strategy daily-20261014T120113Z-m004-t2-f3906dafaf2d-1_1_1-conservative --approve
```
