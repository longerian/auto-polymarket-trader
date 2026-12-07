# Daily strategy plan 20260916T000325Z

Preferred mode: conservative

No order or cancellation was sent.

## m005: Celtic FC vs Ferencvárosi TC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.58 | 0.58 | 5 | 12.86 | 1.00 | 38.077175 | 30.461740 | 7.615435 | 5.244565 |
| conservative | NO TRADE | home | 0.58 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260916T000325Z # strategy daily-20260916T000325Z-m005-t2-b7cc513a387d-1_1_1-conservative --approve
```
