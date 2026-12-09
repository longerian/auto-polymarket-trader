# Daily strategy plan 20261207T000123Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Viking FK vs Feyenoord Rotterdam

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.47 | 0.47 | 5 | 6.30 | 0.50 | 15.197335 | 12.157868 | 3.039467 | 3.260533 |
| conservative | NO TRADE | home | 0.47 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261207T000123Z # strategy daily-20261207T000123Z-m001-t2-1779da6ba0e9-1_1_1-conservative --approve
```
