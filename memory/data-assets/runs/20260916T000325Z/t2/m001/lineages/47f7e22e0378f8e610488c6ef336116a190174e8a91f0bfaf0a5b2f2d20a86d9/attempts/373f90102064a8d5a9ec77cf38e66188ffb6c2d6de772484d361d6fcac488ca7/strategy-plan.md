# Daily strategy plan 20260916T000325Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: OFI vs TSG 1899 Hoffenheim

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.74 | 0.74 | 5 | 10.16 | 1.00 | 38.0807 | 30.464560 | 7.616140 | 2.543860 |
| conservative | NO TRADE | away | 0.74 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260916T000325Z # strategy daily-20260916T000325Z-m001-t2-373f90102064-1_1_1-conservative --approve
```
