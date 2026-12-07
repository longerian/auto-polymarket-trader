# Daily strategy plan 20261008T120115Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Arsenal FC vs Leeds United FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.69 | 0.69 | 5 | 10.86 | 1.00 | 38.04774 | 30.438192 | 7.609548 | 3.250452 |
| conservative | NO TRADE | home | 0.69 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261008T120115Z # strategy daily-20261008T120115Z-m001-t2-95958304d9aa-1_1_1-conservative --approve
```
