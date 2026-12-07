# Daily strategy plan 20260912T120522Z

Preferred mode: conservative

No order or cancellation was sent.

## m003: Lille OSC vs ES Troyes AC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.68 | 0.68 | 5 | 11.03 | 1.00 | 38.102035 | 30.481628 | 7.620407 | 3.409593 |
| conservative | NO TRADE | home | 0.68 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260912T120522Z # strategy daily-20260912T120522Z-m003-t2-209d99dfe8ec-1_1_1-conservative --approve
```
