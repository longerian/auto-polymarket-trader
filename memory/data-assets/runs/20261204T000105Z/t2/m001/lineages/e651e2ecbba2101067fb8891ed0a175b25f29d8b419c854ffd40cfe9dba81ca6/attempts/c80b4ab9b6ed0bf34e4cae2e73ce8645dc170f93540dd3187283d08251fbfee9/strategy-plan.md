# Daily strategy plan 20261204T000105Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Chelsea FC vs Liverpool FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.47 | 0.47 | 5 | 6.30 | 0.50 | 15.197335 | 12.157868 | 3.039467 | 3.260533 |
| conservative | NO TRADE | away | 0.47 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261204T000105Z # strategy daily-20261204T000105Z-m001-t2-c80b4ab9b6ed-1_1_1-conservative --approve
```
