# Daily strategy plan 20261008T000405Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: BV Borussia 09 Dortmund vs SV Werder Bremen

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.72 | 0.72 | 5 | 10.43 | 1.00 | 38.073675 | 30.458940 | 7.614735 | 2.815265 |
| conservative | NO TRADE | home | 0.72 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261008T000405Z # strategy daily-20261008T000405Z-m001-t2-f3f34de33857-1_1_1-conservative --approve
```
