# Daily strategy plan 20260912T120522Z

Preferred mode: conservative

No order or cancellation was sent.

## m005: RB Leipzig vs Hamburger SV

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.73 | 0.73 | 5 | 10.30 | 1.00 | 38.102535 | 30.482028 | 7.620507 | 2.679493 |
| conservative | NO TRADE | home | 0.73 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260912T120522Z # strategy daily-20260912T120522Z-m005-t2-e854404b3b70-1_1_1-conservative --approve
```
