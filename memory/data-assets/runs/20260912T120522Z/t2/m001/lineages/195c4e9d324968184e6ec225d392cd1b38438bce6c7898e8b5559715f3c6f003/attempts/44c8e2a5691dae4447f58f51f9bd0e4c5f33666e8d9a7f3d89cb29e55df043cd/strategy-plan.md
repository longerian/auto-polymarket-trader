# Daily strategy plan 20260912T120522Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: RC Celta de Vigo vs Málaga CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.57 | 0.57 | 5 | 13.08 | 1.00 | 38.07948 | 30.463584 | 7.615896 | 5.464104 |
| conservative | NO TRADE | home | 0.57 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260912T120522Z # strategy daily-20260912T120522Z-m001-t2-44c8e2a5691d-1_1_1-conservative --approve
```
