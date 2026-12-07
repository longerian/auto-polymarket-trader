# Daily strategy plan 20261009T000502Z

Preferred mode: conservative

No order or cancellation was sent.

## m012: Lille OSC vs Le Havre AC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.67 | 0.67 | 5 | 11.18 | 1.00 | 38.070975 | 30.456780 | 7.614195 | 3.565805 |
| conservative | NO TRADE | home | 0.67 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261009T000502Z # strategy daily-20261009T000502Z-m012-t2-8b2d1e045031-1_1_1-conservative --approve
```
